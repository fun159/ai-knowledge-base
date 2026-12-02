import unittest

from app.rag.chunking import StructureAwareChunker


class StructureAwareChunkerTests(unittest.TestCase):
    def test_carries_nested_heading_path_into_each_chunk(self) -> None:
        markdown = """
# 第一章
章节介绍。

## 仿真方法
第一句。第二句。第三句。

## 实验结果
结果内容。
"""
        chunker = StructureAwareChunker(chunk_size=24, overlap=4)

        chunks = chunker.chunk(markdown)

        method_chunks = [chunk for chunk in chunks if chunk.heading_path == "第一章 > 仿真方法"]
        self.assertGreaterEqual(len(method_chunks), 1)
        self.assertTrue(all(chunk.content.startswith("章节：第一章 > 仿真方法") for chunk in method_chunks))
        self.assertEqual(chunks[-1].heading_path, "第一章 > 实验结果")

    def test_plain_text_falls_back_to_normal_chunking(self) -> None:
        chunks = StructureAwareChunker(chunk_size=20, overlap=4).chunk("没有标题的普通文档。")

        self.assertEqual(len(chunks), 1)
        self.assertIsNone(chunks[0].heading_path)
        self.assertEqual(chunks[0].content, "没有标题的普通文档。")

    def test_heading_only_markdown_still_produces_a_chunk(self) -> None:
        chunks = StructureAwareChunker().chunk("# 只有标题")

        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].content, "# 只有标题")

    def test_pagebreaks_create_page_scoped_chunks_and_keep_heading_path(self) -> None:
        markdown = """
# 第一章
第一页内容。

<!-- pagebreak -->

第二页内容。

## 方法
第二页方法。

<!-- pagebreak -->

第三页方法。
"""

        chunks = StructureAwareChunker(chunk_size=80, overlap=8).chunk(markdown)

        self.assertEqual([chunk.page_number for chunk in chunks], [1, 2, 2, 3])
        self.assertEqual(chunks[1].heading_path, "第一章")
        self.assertEqual(chunks[2].heading_path, "第一章 > 方法")
        self.assertEqual(chunks[3].heading_path, "第一章 > 方法")
        self.assertTrue(all("pagebreak" not in chunk.content for chunk in chunks))


if __name__ == "__main__":
    unittest.main()
