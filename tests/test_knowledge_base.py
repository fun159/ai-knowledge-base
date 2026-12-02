import unittest

from app.rag.answerability import AnswerabilityGuard
from app.rag.evaluation import RetrievalCase, evaluate_retrieval
from app.rag.knowledge_base import KnowledgeBase
from app.rag.models import KnowledgeChunk, RerankResponse, VectorHit
from app.rag.retrieval_tuning import RetrievalTuning


CHUNKS = [
    KnowledgeChunk(1, 10, 0, "FastAPI 是一个 Python Web 框架。", "backend.md"),
    KnowledgeChunk(2, 10, 1, "向量检索可以召回语义相关的资料。", "backend.md"),
    KnowledgeChunk(3, 11, 0, "Docker Compose 可以编排多个容器。", "deploy.md"),
]


class InMemoryRepository:
    def list_all(self) -> list[KnowledgeChunk]:
        return CHUNKS.copy()

    def list_by_document(self, document_id: int) -> list[KnowledgeChunk]:
        return [chunk for chunk in CHUNKS if chunk.document_id == document_id]


class FixedVectorIndex:
    def __init__(self, hits: list[VectorHit] | None = None, fail: bool = False) -> None:
        self.hits = hits or []
        self.fail = fail
        self.indexed_ids: list[int] = []
        self.deleted_document_ids: list[int] = []

    def upsert(self, chunks: list[KnowledgeChunk]) -> None:
        self.indexed_ids.extend(chunk.id for chunk in chunks)

    def search(self, query: str, limit: int) -> list[VectorHit]:
        if self.fail:
            raise RuntimeError("vector store unavailable")
        return self.hits[:limit]

    def delete_document(self, document_id: int) -> None:
        self.deleted_document_ids.append(document_id)


class ReverseReranker:
    def rerank(self, query, candidates, limit):
        return RerankResponse(
            results=tuple(list(reversed(candidates))[:limit]),
            cache_hits=0,
            model_evaluations=len(candidates),
        )


class RecordingReranker:
    def __init__(self) -> None:
        self.candidate_ids = []

    def rerank(self, query, candidates, limit):
        self.candidate_ids = [candidate.chunk.id for candidate in candidates]
        return RerankResponse(
            results=tuple(candidates[:limit]),
            cache_hits=0,
            model_evaluations=len(candidates),
        )


class KnowledgeBaseTests(unittest.TestCase):
    def test_hybrid_search_fuses_keyword_and_vector_rankings(self) -> None:
        vector = FixedVectorIndex([VectorHit(2, 0.9), VectorHit(1, 0.8)])
        knowledge_base = KnowledgeBase(InMemoryRepository(), vector)

        response = knowledge_base.search("FastAPI 框架", limit=2)

        self.assertEqual(response.mode, "hybrid_rrf")
        self.assertEqual([result.chunk.id for result in response.results], [1, 2])
        self.assertEqual(response.results[0].keyword_rank, 1)
        self.assertEqual(response.results[0].vector_rank, 2)

    def test_vector_failure_falls_back_to_keyword_with_warning(self) -> None:
        knowledge_base = KnowledgeBase(InMemoryRepository(), FixedVectorIndex(fail=True))

        response = knowledge_base.search("Docker 容器", limit=2)

        self.assertEqual(response.mode, "keyword_fallback")
        self.assertEqual(response.results[0].chunk.id, 3)
        self.assertIn("RuntimeError", response.warning or "")

    def test_reranker_can_replace_the_final_candidate_order(self) -> None:
        vector = FixedVectorIndex([VectorHit(2, 0.9), VectorHit(1, 0.8)])
        knowledge_base = KnowledgeBase(InMemoryRepository(), vector, ReverseReranker())

        response = knowledge_base.search("FastAPI 框架", limit=2)

        self.assertEqual(response.mode, "hybrid_rrf_reranked")
        self.assertEqual([result.chunk.id for result in response.results], [2, 1])
        self.assertEqual(response.diagnostics["reranker_model_evaluations"], 2)

    def test_answerability_guard_removes_weak_evidence(self) -> None:
        vector = FixedVectorIndex([VectorHit(2, 0.2), VectorHit(1, 0.1)])
        guard = AnswerabilityGuard(enabled=True, vector_threshold=0.5)
        knowledge_base = KnowledgeBase(InMemoryRepository(), vector, answerability_guard=guard)

        response = knowledge_base.search("完全无关的问题", limit=2)

        self.assertEqual(response.results, [])
        self.assertEqual(response.mode, "hybrid_rrf_abstained")
        self.assertEqual(response.diagnostics["answerability_rejected"], 1)
        self.assertEqual(response.diagnostics["answerability_signal"], "vector")

    def test_index_and_delete_are_hidden_behind_the_interface(self) -> None:
        vector = FixedVectorIndex()
        knowledge_base = KnowledgeBase(InMemoryRepository(), vector)

        indexed_count = knowledge_base.index_document(10)
        knowledge_base.remove_document(10)

        self.assertEqual(indexed_count, 2)
        self.assertEqual(vector.indexed_ids, [1, 2])
        self.assertEqual(vector.deleted_document_ids, [10])

    def test_reranker_candidates_include_adjacent_chunks(self) -> None:
        vector = FixedVectorIndex([VectorHit(1, 0.9)])
        reranker = RecordingReranker()
        tuning = RetrievalTuning(
            candidate_multiplier=3,
            keyword_idf_enabled=False,
            query_expansion_enabled=False,
            neighbor_expansion_radius=1,
        )
        knowledge_base = KnowledgeBase(
            InMemoryRepository(),
            vector,
            reranker,
            tuning=tuning,
        )

        response = knowledge_base.search("semantic-only", limit=2)

        self.assertEqual(reranker.candidate_ids[:2], [1, 2])
        self.assertEqual(response.diagnostics["neighbor_candidates"], 1)

    def test_evaluation_reports_hit_recall_and_mrr(self) -> None:
        knowledge_base = KnowledgeBase(InMemoryRepository())
        cases = [
            RetrievalCase("FastAPI 框架", frozenset({1})),
            RetrievalCase("Docker 容器", frozenset({3})),
        ]

        metrics = evaluate_retrieval(knowledge_base, cases, k=2)

        self.assertEqual(metrics.case_count, 2)
        self.assertEqual(metrics.hit_rate, 1.0)
        self.assertEqual(metrics.recall, 1.0)
        self.assertEqual(metrics.mean_reciprocal_rank, 1.0)
        self.assertGreaterEqual(metrics.average_latency_ms, 0)
        self.assertGreaterEqual(metrics.p95_latency_ms, 0)
        self.assertEqual(len(metrics.cases), 2)
        self.assertTrue(all(case.hit for case in metrics.cases))

    def test_evaluation_tracks_unanswerable_cases_separately(self) -> None:
        knowledge_base = KnowledgeBase(InMemoryRepository())
        cases = [
            RetrievalCase(
                "论文有没有说明 GPU 型号？",
                frozenset(),
                category="unanswerable",
                answerable=False,
            )
        ]

        metrics = evaluate_retrieval(knowledge_base, cases, k=2)

        self.assertEqual(metrics.answerable_case_count, 0)
        self.assertEqual(metrics.no_answer_case_count, 1)
        self.assertEqual(metrics.no_answer_accuracy, 1.0)
        self.assertTrue(metrics.cases[0].abstained)


if __name__ == "__main__":
    unittest.main()
