from collections import OrderedDict
from hashlib import blake2b
from threading import Lock

from app.rag.models import RerankResponse, SearchResult


class CrossEncoderReranker:
    """Lazy CrossEncoder adapter with a bounded, thread-safe pair-score cache."""

    def __init__(
        self,
        model_name: str,
        *,
        backend: str = "torch",
        max_candidates: int = 15,
        cache_size: int = 2048,
        model_factory=None,
    ) -> None:
        if max_candidates <= 0:
            raise ValueError("max_candidates must be positive")
        if backend not in {"torch", "onnx"}:
            raise ValueError("backend must be 'torch' or 'onnx'")
        if cache_size < 0:
            raise ValueError("cache_size must be non-negative")
        self._model_name = model_name
        self._backend = backend
        self._max_candidates = max_candidates
        self._cache_size = cache_size
        self._model_factory = model_factory
        self._model = None
        self._model_lock = Lock()
        self._prediction_lock = Lock()
        self._cache_lock = Lock()
        self._score_cache: OrderedDict[str, float] = OrderedDict()

    def rerank(
        self,
        query: str,
        candidates: list[SearchResult],
        limit: int,
    ) -> RerankResponse:
        if not candidates:
            return RerankResponse(results=(), cache_hits=0, model_evaluations=0)
        candidates = candidates[:self._max_candidates]
        scores: list[float | None] = [None] * len(candidates)
        missing_indexes: list[int] = []
        missing_pairs: list[tuple[str, str]] = []
        keys = [self._cache_key(query, candidate.chunk.content) for candidate in candidates]
        for index, key in enumerate(keys):
            cached_score = self._cache_get(key)
            if cached_score is None:
                missing_indexes.append(index)
                missing_pairs.append((query, candidates[index].chunk.content))
            else:
                scores[index] = cached_score

        if missing_pairs:
            with self._prediction_lock:
                predictions = self._get_model().predict(
                    missing_pairs,
                    show_progress_bar=False,
                )
            for index, prediction in zip(missing_indexes, predictions, strict=True):
                score = float(prediction)
                scores[index] = score
                self._cache_put(keys[index], score)

        reranked = [
            SearchResult(
                chunk=candidate.chunk,
                score=candidate.score,
                keyword_rank=candidate.keyword_rank,
                vector_rank=candidate.vector_rank,
                keyword_score=candidate.keyword_score,
                vector_score=candidate.vector_score,
                reranker_score=float(score),
            )
            for candidate, score in zip(candidates, scores, strict=True)
        ]
        reranked.sort(
            key=lambda result: (
                -(result.reranker_score or 0.0),
                -result.score,
                result.chunk.filename,
                result.chunk.chunk_index,
            )
        )
        return RerankResponse(
            results=tuple(reranked[:limit]),
            cache_hits=len(candidates) - len(missing_pairs),
            model_evaluations=len(missing_pairs),
        )

    def _get_model(self):
        if self._model is None:
            with self._model_lock:
                if self._model is None:
                    if self._model_factory is None:
                        from sentence_transformers import CrossEncoder

                        self._model = CrossEncoder(
                            self._model_name,
                            backend=self._backend,
                        )
                    else:
                        self._model = self._model_factory(self._model_name)
        return self._model

    def _cache_key(self, query: str, content: str) -> str:
        payload = f"{self._model_name}\0{self._backend}\0{query}\0{content}"
        return blake2b(payload.encode("utf-8"), digest_size=20).hexdigest()

    def _cache_get(self, key: str) -> float | None:
        if self._cache_size == 0:
            return None
        with self._cache_lock:
            score = self._score_cache.get(key)
            if score is not None:
                self._score_cache.move_to_end(key)
            return score

    def _cache_put(self, key: str, score: float) -> None:
        if self._cache_size == 0:
            return
        with self._cache_lock:
            self._score_cache[key] = score
            self._score_cache.move_to_end(key)
            while len(self._score_cache) > self._cache_size:
                self._score_cache.popitem(last=False)
