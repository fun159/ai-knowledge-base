from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.rag.text import decode_text


class DocumentParsingError(ValueError):
    pass


class UnsupportedDocumentError(DocumentParsingError):
    pass


class DocumentTooLargeError(DocumentParsingError):
    pass


class StructuredDocumentConverter(Protocol):
    def convert_to_markdown(
        self,
        *,
        filename: str,
        content: bytes,
        max_pages: int,
        max_file_size: int,
    ) -> str: ...


@dataclass(frozen=True)
class ParsedDocument:
    filename: str
    text: str
    parser: str
    unresolved_formula_count: int = 0


class DocumentParser:
    """Validate and normalize supported documents behind one parsing interface."""

    TEXT_SUFFIXES = {".txt", ".md"}
    STRUCTURED_SUFFIXES = {".pdf", ".docx"}

    def __init__(
        self,
        structured_converter: StructuredDocumentConverter,
        *,
        max_file_size: int,
        max_pages: int,
    ) -> None:
        self._structured_converter = structured_converter
        self._max_file_size = max_file_size
        self._max_pages = max_pages

    @property
    def supported_suffixes(self) -> tuple[str, ...]:
        return tuple(sorted(self.TEXT_SUFFIXES | self.STRUCTURED_SUFFIXES))

    def parse(self, filename: str, content: bytes) -> ParsedDocument:
        safe_filename = Path(filename).name
        suffix = Path(safe_filename).suffix.lower()
        if suffix not in self.TEXT_SUFFIXES | self.STRUCTURED_SUFFIXES:
            supported = ", ".join(self.supported_suffixes)
            raise UnsupportedDocumentError(f"不支持 {suffix or '无扩展名'} 文件；当前支持：{supported}。")
        if len(content) > self._max_file_size:
            max_mb = self._max_file_size / (1024 * 1024)
            raise DocumentTooLargeError(f"文件超过 {max_mb:g} MB 上传限制。")
        if not content:
            raise DocumentParsingError("文件为空，无法建立知识库。")

        if suffix in self.TEXT_SUFFIXES:
            text = decode_text(content)
            parser_name = "plain_text"
        else:
            try:
                text = self._structured_converter.convert_to_markdown(
                    filename=safe_filename,
                    content=content,
                    max_pages=self._max_pages,
                    max_file_size=self._max_file_size,
                )
            except DocumentParsingError:
                raise
            except Exception as error:
                raise DocumentParsingError(
                    f"{suffix.removeprefix('.').upper()} 文档解析失败：{type(error).__name__}"
                ) from error
            parser_name = "docling"

        normalized = text.strip()
        if not normalized:
            raise DocumentParsingError("文档解析后没有可索引的文本内容。")
        return ParsedDocument(
            filename=safe_filename,
            text=normalized,
            parser=parser_name,
            unresolved_formula_count=normalized.count("<!-- formula-not-decoded -->"),
        )
