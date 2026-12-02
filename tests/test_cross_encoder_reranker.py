import unittest

from app.rag.adapters.cross_encoder_reranker import CrossEncoderReranker
from app.rag.models import KnowledgeChunk, SearchResult


class FakeCrossEncoder:
    def __init__(self) -> None:
        self.pairs = []

    def predict(self, pairs, show_progress_bar=False):
        self.pairs.extend(pairs)
        return list(range(len(pairs)))


class CrossEncoderRerankerTests(unittest.TestCase):
    def test_scores_only_the_configured_candidate_budget(self) -> None:
        model = FakeCrossEncoder()
        reranker = CrossEncoderReranker(
            "fake-model",
            max_candidates=3,
            model_factory=lambda _: model,
        )
        candidates = [
            SearchResult(
                chunk=KnowledgeChunk(index, 1, index, f"content {index}", "doc.md"),
                score=1 / (index + 1),
            )
            for index in range(6)
        ]

        results = reranker.rerank("question", candidates, limit=2)

        self.assertEqual(len(model.pairs), 3)
        self.assertEqual([result.chunk.id for result in results.results], [2, 1])
        self.assertEqual(results.cache_hits, 0)
        self.assertEqual(results.model_evaluations, 3)

    def test_rejects_an_empty_candidate_budget(self) -> None:
        with self.assertRaises(ValueError):
            CrossEncoderReranker("fake-model", max_candidates=0)

    def test_rejects_an_unknown_backend(self) -> None:
        with self.assertRaises(ValueError):
            CrossEncoderReranker("fake-model", backend="unknown")

    def test_reuses_cached_pair_scores(self) -> None:
        model = FakeCrossEncoder()
        reranker = CrossEncoderReranker(
            "fake-model",
            max_candidates=2,
            cache_size=10,
            model_factory=lambda _: model,
        )
        candidates = [
            SearchResult(KnowledgeChunk(1, 1, 0, "one", "doc.md"), 1.0),
            SearchResult(KnowledgeChunk(2, 1, 1, "two", "doc.md"), 0.5),
        ]

        first = reranker.rerank("question", candidates, limit=2)
        second = reranker.rerank("question", candidates, limit=2)

        self.assertEqual(len(model.pairs), 2)
        self.assertEqual(
            [result.chunk.id for result in first.results],
            [result.chunk.id for result in second.results],
        )
        self.assertEqual(first.model_evaluations, 2)
        self.assertEqual(second.cache_hits, 2)
        self.assertEqual(second.model_evaluations, 0)

    def test_rejects_a_negative_cache_size(self) -> None:
        with self.assertRaises(ValueError):
            CrossEncoderReranker("fake-model", cache_size=-1)


if __name__ == "__main__":
    unittest.main()
