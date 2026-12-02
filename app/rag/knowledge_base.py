from app.rag.answerability import AnswerabilityGuard
from app.rag.keyword import KeywordRanker
from app.rag.models import KnowledgeChunk, RetrievalResponse, SearchResult
from app.rag.ports import ChunkRepository, Reranker, VectorIndex
from app.rag.retrieval_tuning import RetrievalTuning


class KnowledgeBase:
    """Deep retrieval module: indexing, fallback and rank fusion behind one interface."""

    def __init__(
        self,
        repository: ChunkRepository,
        vector_index: VectorIndex | None = None,
        reranker: Reranker | None = None,
        answerability_guard: AnswerabilityGuard | None = None,
        *,
        fusion_constant: int = 60,
        candidate_multiplier: int | None = None,
        tuning: RetrievalTuning | None = None,
    ) -> None:
        self._repository = repository
        self._vector_index = vector_index
        self._reranker = reranker
        self._answerability_guard = answerability_guard or AnswerabilityGuard()
        self._tuning = tuning or RetrievalTuning.baseline()
        self._keyword = KeywordRanker(
            idf_enabled=self._tuning.keyword_idf_enabled,
            query_expansion_enabled=self._tuning.query_expansion_enabled,
        )
        self._fusion_constant = fusion_constant
        self._candidate_multiplier = (
            candidate_multiplier
            if candidate_multiplier is not None
            else self._tuning.candidate_multiplier
        )

    def index_document(self, document_id: int) -> int:
        if self._vector_index is None:
            return 0
        chunks = self._repository.list_by_document(document_id)
        if chunks:
            self._vector_index.upsert(chunks)
        return len(chunks)

    def list_document_chunks(self, document_id: int) -> list[KnowledgeChunk]:
        return self._repository.list_by_document(document_id)

    def remove_document(self, document_id: int) -> None:
        if self._vector_index is not None:
            self._vector_index.delete_document(document_id)

    def search(
        self,
        query: str,
        limit: int = 6,
        *,
        knowledge_base_id: int | None = None,
    ) -> RetrievalResponse:
        if limit <= 0:
            raise ValueError("limit must be positive")

        chunks = (
            self._repository.list_all()
            if knowledge_base_id is None
            else self._repository.list_all(knowledge_base_id)
        )
        candidate_limit = max(limit, limit * self._candidate_multiplier)
        keyword_results = self._keyword.rank(query, chunks, candidate_limit)

        if self._vector_index is None:
            return self._build_response(
                question=query,
                results=self._with_keyword_ranks(keyword_results[:limit]),
                mode="keyword",
                diagnostics={
                    "corpus_chunks": len(chunks),
                    **self._tuning_diagnostics(),
                },
            )

        try:
            vector_hits = self._vector_index.search(query, candidate_limit)
        except Exception as error:
            return self._build_response(
                question=query,
                results=self._with_keyword_ranks(keyword_results[:limit]),
                mode="keyword_fallback",
                warning=f"向量检索不可用：{type(error).__name__}",
                diagnostics={
                    "corpus_chunks": len(chunks),
                    **self._tuning_diagnostics(),
                },
            )

        chunk_by_id = {chunk.id: chunk for chunk in chunks}
        fused_scores: dict[int, float] = {}
        keyword_ranks: dict[int, int] = {}
        vector_ranks: dict[int, int] = {}
        vector_scores: dict[int, float] = {}

        for rank, result in enumerate(keyword_results, start=1):
            chunk_id = result.chunk.id
            keyword_ranks[chunk_id] = rank
            fused_scores[chunk_id] = fused_scores.get(chunk_id, 0.0) + self._rrf(rank)

        for rank, hit in enumerate(vector_hits, start=1):
            if hit.chunk_id not in chunk_by_id:
                continue
            vector_ranks[hit.chunk_id] = rank
            vector_scores[hit.chunk_id] = hit.score
            fused_scores[hit.chunk_id] = fused_scores.get(hit.chunk_id, 0.0) + self._rrf(rank)

        ordered_ids = sorted(
            fused_scores,
            key=lambda chunk_id: (
                -fused_scores[chunk_id],
                chunk_by_id[chunk_id].filename,
                chunk_by_id[chunk_id].chunk_index,
            ),
        )[:candidate_limit]
        candidate_ids = ordered_ids
        neighbor_scores: dict[int, float] = {}
        if self._reranker is not None and self._tuning.neighbor_expansion_radius:
            candidate_ids, neighbor_scores = self._expand_neighbor_candidates(
                ordered_ids,
                chunks,
                fused_scores,
                candidate_limit,
            )
        keyword_scores = {
            result.chunk.id: result.keyword_score for result in keyword_results
        }
        candidates = [
            SearchResult(
                chunk=chunk_by_id[chunk_id],
                score=(
                    fused_scores[chunk_id]
                    if chunk_id in fused_scores
                    else neighbor_scores[chunk_id]
                ),
                keyword_rank=keyword_ranks.get(chunk_id),
                vector_rank=vector_ranks.get(chunk_id),
                keyword_score=keyword_scores.get(chunk_id),
                vector_score=vector_scores.get(chunk_id),
            )
            for chunk_id in candidate_ids
        ]
        reranker_warning = None
        reranker_cache_hits = 0
        reranker_model_evaluations = 0
        if self._reranker is not None:
            try:
                reranked = self._reranker.rerank(query, candidates, limit)
                results = list(reranked.results)
                reranker_cache_hits = reranked.cache_hits
                reranker_model_evaluations = reranked.model_evaluations
                response_mode = "hybrid_rrf_reranked"
            except Exception as error:
                results = candidates[:limit]
                response_mode = "hybrid_rrf"
                reranker_warning = f"重排序不可用，已使用 RRF 结果：{type(error).__name__}"
        else:
            results = candidates[:limit]
            response_mode = "hybrid_rrf"
        return self._build_response(
            question=query,
            results=results,
            mode=response_mode,
            warning=reranker_warning,
            diagnostics={
                "corpus_chunks": len(chunks),
                "keyword_candidates": len(keyword_results),
                "vector_candidates": len(vector_hits),
                "reranked_candidates": len(candidates) if self._reranker is not None else 0,
                "reranker_cache_hits": reranker_cache_hits,
                "reranker_model_evaluations": reranker_model_evaluations,
                "neighbor_candidates": len(neighbor_scores),
                **self._tuning_diagnostics(),
            },
        )

    def _build_response(
        self,
        *,
        question: str,
        results: list[SearchResult],
        mode: str,
        diagnostics: dict[str, int | float | str],
        warning: str | None = None,
    ) -> RetrievalResponse:
        decision = self._answerability_guard.decide(
            results,
            mode,
            question=question,
            evidence_results=results,
        )
        diagnostics = {
            **diagnostics,
            "answerability_accepted": int(decision.accepted),
            "answerability_signal": decision.signal,
            "answerability_reason": decision.reason,
        }
        if decision.score is not None:
            diagnostics["answerability_score"] = decision.score
        if decision.threshold is not None:
            diagnostics["answerability_threshold"] = decision.threshold
        if decision.evidence_sufficiency_score is not None:
            diagnostics["evidence_sufficiency_score"] = decision.evidence_sufficiency_score
        if decision.evidence_requirement is not None:
            diagnostics["evidence_requirement"] = decision.evidence_requirement
        if results and not decision.accepted:
            diagnostics["answerability_rejected"] = 1
            return RetrievalResponse(
                results=[],
                mode=f"{mode}_abstained",
                warning=warning,
                diagnostics=diagnostics,
            )
        return RetrievalResponse(
            results=results,
            mode=mode,
            warning=warning,
            diagnostics=diagnostics,
        )

    def _rrf(self, rank: int) -> float:
        return 1.0 / (self._fusion_constant + rank)

    def _expand_neighbor_candidates(
        self,
        ordered_ids: list[int],
        chunks: list[KnowledgeChunk],
        fused_scores: dict[int, float],
        limit: int,
    ) -> tuple[list[int], dict[int, float]]:
        chunk_by_id = {chunk.id: chunk for chunk in chunks}
        chunk_id_by_position = {
            (chunk.document_id, chunk.chunk_index): chunk.id for chunk in chunks
        }
        expanded: list[int] = []
        seen: set[int] = set()
        neighbor_scores: dict[int, float] = {}
        for source_id in ordered_ids:
            source = chunk_by_id[source_id]
            for candidate_id, distance in self._candidate_neighborhood(
                source,
                chunk_id_by_position,
            ):
                if candidate_id in seen:
                    continue
                seen.add(candidate_id)
                expanded.append(candidate_id)
                if candidate_id not in fused_scores:
                    neighbor_scores[candidate_id] = (
                        fused_scores[source_id]
                        * self._tuning.neighbor_score_decay**distance
                    )
                if len(expanded) >= limit:
                    return expanded, neighbor_scores
        return expanded, neighbor_scores

    def _candidate_neighborhood(
        self,
        source: KnowledgeChunk,
        chunk_id_by_position: dict[tuple[int, int], int],
    ) -> list[tuple[int, int]]:
        candidates = [(source.id, 0)]
        for distance in range(1, self._tuning.neighbor_expansion_radius + 1):
            for offset in (-distance, distance):
                candidate_id = chunk_id_by_position.get(
                    (source.document_id, source.chunk_index + offset)
                )
                if candidate_id is not None:
                    candidates.append((candidate_id, distance))
        return candidates

    def _tuning_diagnostics(self) -> dict[str, int | float | str]:
        return {
            "candidate_multiplier": self._candidate_multiplier,
            "keyword_idf_enabled": int(self._tuning.keyword_idf_enabled),
            "query_expansion_enabled": int(self._tuning.query_expansion_enabled),
            "neighbor_expansion_radius": self._tuning.neighbor_expansion_radius,
        }

    @staticmethod
    def _with_keyword_ranks(results: list[SearchResult]) -> list[SearchResult]:
        return [
            SearchResult(
                chunk=result.chunk,
                score=result.score,
                keyword_rank=rank,
                keyword_score=result.keyword_score,
                vector_score=result.vector_score,
                reranker_score=result.reranker_score,
            )
            for rank, result in enumerate(results, start=1)
        ]
