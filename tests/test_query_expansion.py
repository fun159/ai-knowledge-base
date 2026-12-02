import unittest

from app.rag.keyword import KeywordRanker
from app.rag.models import KnowledgeChunk
from app.rag.query_expansion import QueryExpander


class QueryExpansionTests(unittest.TestCase):
    def test_expands_known_terms_without_external_calls(self) -> None:
        expanded = QueryExpander().expand("如何验证导通方案？")

        self.assertIn("贯通", expanded)
        self.assertIn("连通", expanded)
        self.assertIn("检验", expanded)
        self.assertIn("配比", expanded)

    def test_leaves_unknown_query_unchanged(self) -> None:
        self.assertEqual(QueryExpander().expand("FastAPI 路由"), "FastAPI 路由")

    def test_idf_promotes_rare_discriminative_terms(self) -> None:
        chunks = [
            KnowledgeChunk(1, 1, 0, "common common", "a.md"),
            KnowledgeChunk(2, 1, 1, "common rare", "a.md"),
            KnowledgeChunk(3, 1, 2, "common other", "a.md"),
        ]

        results = KeywordRanker(idf_enabled=True).rank("common rare", chunks, 3)

        self.assertEqual(results[0].chunk.id, 2)


if __name__ == "__main__":
    unittest.main()
