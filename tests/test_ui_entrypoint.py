import unittest
from pathlib import Path

from starlette.responses import Response

from app.ui import apply_ui_cache_headers, build_ui_redirect


class UiEntrypointTests(unittest.TestCase):
    def test_root_redirects_to_ui(self) -> None:
        response = build_ui_redirect()

        self.assertEqual(response.status_code, 307)
        self.assertEqual(response.headers["location"], "/ui/")

    def test_ui_disables_cache_and_accepts_enterprise_documents(self) -> None:
        response = apply_ui_cache_headers("/ui/", Response())
        html = Path("static/index.html").read_text(encoding="utf-8")

        self.assertIn("no-store", response.headers.get("cache-control", ""))
        self.assertIn(".pdf", html)
        self.assertIn(".docx", html)
        self.assertIn('id="fileInput"', html)
        self.assertIn("multiple", html)
        self.assertIn("/documents/upload-batch", html)
        self.assertIn("RAG 检索评测", html)
        self.assertIn("/evaluations/retrieval", html)
        self.assertIn("拒答准确率", html)
        self.assertIn("系统已拒答", html)
        self.assertIn("文档版本管理", html)
        self.assertIn("/versions", html)
        self.assertIn("/current", html)


if __name__ == "__main__":
    unittest.main()
