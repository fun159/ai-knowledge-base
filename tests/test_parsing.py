import unittest

from app.rag.parsing import (
    DocumentParser,
    DocumentParsingError,
    DocumentTooLargeError,
    UnsupportedDocumentError,
)


class FakeStructuredConverter:
    def __init__(self, markdown: str = "# 标题\n\n解析后的正文") -> None:
        self.markdown = markdown
        self.calls: list[dict] = []

    def convert_to_markdown(self, **kwargs) -> str:
        self.calls.append(kwargs)
        return self.markdown


class DocumentParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.converter = FakeStructuredConverter()
        self.parser = DocumentParser(
            self.converter,
            max_file_size=100,
            max_pages=12,
        )

    def test_plain_text_uses_lightweight_parser(self) -> None:
        result = self.parser.parse("notes.md", "中文内容".encode("utf-8"))

        self.assertEqual(result.text, "中文内容")
        self.assertEqual(result.parser, "plain_text")
        self.assertEqual(self.converter.calls, [])

    def test_pdf_uses_structured_converter_and_sanitizes_filename(self) -> None:
        result = self.parser.parse("../reports/annual.pdf", b"fake-pdf")

        self.assertEqual(result.filename, "annual.pdf")
        self.assertEqual(result.parser, "docling")
        self.assertEqual(result.text, "# 标题\n\n解析后的正文")
        self.assertEqual(self.converter.calls[0]["max_pages"], 12)

    def test_rejects_unsupported_format(self) -> None:
        with self.assertRaises(UnsupportedDocumentError):
            self.parser.parse("archive.zip", b"content")

    def test_rejects_large_file_before_conversion(self) -> None:
        with self.assertRaises(DocumentTooLargeError):
            self.parser.parse("large.pdf", b"x" * 101)
        self.assertEqual(self.converter.calls, [])

    def test_rejects_empty_converted_document(self) -> None:
        parser = DocumentParser(
            FakeStructuredConverter("  "),
            max_file_size=100,
            max_pages=12,
        )

        with self.assertRaises(DocumentParsingError):
            parser.parse("empty.docx", b"fake-docx")

    def test_reports_unresolved_formula_placeholders(self) -> None:
        parser = DocumentParser(
            FakeStructuredConverter(
                "正文\n\n<!-- formula-not-decoded -->\n\n<!-- formula-not-decoded -->"
            ),
            max_file_size=100,
            max_pages=12,
        )

        result = parser.parse("math.pdf", b"fake-pdf")

        self.assertEqual(result.unresolved_formula_count, 2)


if __name__ == "__main__":
    unittest.main()
