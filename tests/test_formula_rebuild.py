import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app.rag.parsing import DocumentParsingError, ParsedDocument
from tools.rebuild_document_with_formulas import (
    formula_stats,
    read_parse_cache,
    write_parse_cache,
)


class FormulaRebuildTests(unittest.TestCase):
    def test_formula_stats_distinguishes_decoded_and_unresolved_formulas(self) -> None:
        stats = formula_stats(
            "正文 $x + y = 1$\n\n$$z = 2$$\n\n<!-- formula-not-decoded -->"
        )

        self.assertEqual(stats["decoded_formula_count"], 2)
        self.assertEqual(stats["unresolved_formula_count"], 1)
        self.assertEqual(len(stats["decoded_formula_samples"]), 2)

    def test_parse_cache_round_trip_and_source_integrity(self) -> None:
        parsed = ParsedDocument(
            filename="source.pdf",
            text="正文 $$x = 1$$",
            parser="docling",
            unresolved_formula_count=0,
        )
        with TemporaryDirectory(dir=Path.cwd()) as directory:
            cache_path = Path(directory) / "formula-cache.json"
            write_parse_cache(
                cache_path,
                source_sha256="correct-hash",
                parsed=parsed,
            )

            restored = read_parse_cache(
                cache_path,
                source_sha256="correct-hash",
                stored_filename="formula-v2.pdf",
            )
            self.assertEqual(restored.filename, "formula-v2.pdf")
            self.assertEqual(restored.text, parsed.text)

            with self.assertRaises(DocumentParsingError):
                read_parse_cache(
                    cache_path,
                    source_sha256="different-hash",
                    stored_filename="formula-v2.pdf",
                )


if __name__ == "__main__":
    unittest.main()
