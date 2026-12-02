import unittest

from app.rag.text import decode_text, query_terms, split_text


class TextProcessingTests(unittest.TestCase):
    def test_split_text_prefers_sentence_boundaries(self) -> None:
        chunks = split_text("第一句。第二句。\n\n第三段。", chunk_size=8, overlap=2)

        self.assertEqual(chunks, ["第一句。", "句。\n第二句。", "句。\n第三段。"])

    def test_split_text_rejects_invalid_overlap(self) -> None:
        with self.assertRaises(ValueError):
            split_text("内容", chunk_size=10, overlap=10)

    def test_decode_text_accepts_gb18030(self) -> None:
        self.assertEqual(decode_text("中文资料".encode("gb18030")), "中文资料")

    def test_query_terms_extracts_chinese_and_english(self) -> None:
        terms = query_terms("FastAPI 如何处理知识库检索？")

        self.assertIn("fastapi", terms)
        self.assertIn("知识库", terms)
        self.assertNotIn("如何", terms)


if __name__ == "__main__":
    unittest.main()
