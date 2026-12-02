import unittest

from app.rag.citations import CitationContext
from app.rag.models import KnowledgeChunk, SearchResult


def result(index: int, *, page_number: int | None = None) -> SearchResult:
    return SearchResult(
        chunk=KnowledgeChunk(
            id=index,
            document_id=10,
            chunk_index=index - 1,
            content=f"证据内容 {index}",
            filename="report.pdf",
            heading_path="第一章 > 方法",
            page_number=page_number,
        ),
        score=1 / index,
    )


class CitationContextTests(unittest.TestCase):
    def test_limits_prompt_and_evidence_to_the_same_numbered_chunks(self) -> None:
        context = CitationContext.from_results(
            [result(1, page_number=3), result(2), result(3), result(4)],
            limit=3,
        )

        self.assertEqual(len(context.evidence), 3)
        self.assertIn("[资料 1] 文件：report.pdf（第 3 页，第一章 > 方法）", context.prompt)
        self.assertNotIn("证据内容 4", context.prompt)
        self.assertEqual(context.evidence[0].reference, 1)
        self.assertEqual(context.evidence[0].chunk_index, 1)

    def test_validates_and_normalizes_references(self) -> None:
        context = CitationContext.from_results([result(1), result(2)], limit=3)

        validation = context.validate("结论一[资料1]，结论二[资料 2]。")

        self.assertEqual(validation.status, "verified")
        self.assertEqual(validation.answer, "结论一[资料 1]，结论二[资料 2]。")
        self.assertEqual(validation.references, (1, 2))
        self.assertEqual([item.reference for item in validation.cited_evidence], [1, 2])

    def test_rejects_missing_and_out_of_range_references(self) -> None:
        context = CitationContext.from_results([result(1)], limit=3)

        missing = context.validate("没有引用的结论。")
        invalid = context.validate("错误引用。[资料 9]")

        self.assertEqual(missing.status, "missing")
        self.assertEqual(invalid.status, "invalid")
        self.assertEqual(invalid.invalid_references, (9,))

    def test_allows_explicit_abstention_without_a_citation(self) -> None:
        context = CitationContext.from_results([result(1)], limit=3)

        validation = context.validate("资料中没有足够信息。")

        self.assertEqual(validation.status, "abstained")
        self.assertTrue(validation.abstained)


if __name__ == "__main__":
    unittest.main()
