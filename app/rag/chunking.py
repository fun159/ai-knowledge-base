import re
from dataclasses import dataclass

from app.rag.text import split_text


@dataclass(frozen=True)
class DocumentChunk:
    content: str
    heading_path: str | None = None
    page_number: int | None = None


class StructureAwareChunker:
    """Split Markdown while carrying its heading hierarchy into every chunk."""

    def __init__(self, *, chunk_size: int = 700, overlap: int = 120) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        if overlap < 0 or overlap >= chunk_size:
            raise ValueError("overlap must be non-negative and smaller than chunk_size")
        self._chunk_size = chunk_size
        self._overlap = overlap

    def chunk(self, content: str) -> list[DocumentChunk]:
        sections = self._sections(content)
        if not sections and content.strip():
            return [
                DocumentChunk(content=piece)
                for piece in split_text(
                    content,
                    chunk_size=self._chunk_size,
                    overlap=self._overlap,
                )
            ]
        chunks: list[DocumentChunk] = []
        for heading_path, body, page_number in sections:
            prefix = f"章节：{heading_path}\n\n" if heading_path else ""
            body_size = max(100, self._chunk_size - len(prefix))
            overlap = min(self._overlap, body_size - 1)
            for piece in split_text(body, chunk_size=body_size, overlap=overlap):
                chunks.append(
                    DocumentChunk(
                        content=f"{prefix}{piece}".strip(),
                        heading_path=heading_path,
                        page_number=page_number,
                    )
                )
        return chunks

    @staticmethod
    def _sections(content: str) -> list[tuple[str | None, str, int | None]]:
        lines = content.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        pagebreak_pattern = re.compile(r"^\s*<!--\s*pagebreak\s*-->\s*$", re.IGNORECASE)
        page_number: int | None = 1 if any(pagebreak_pattern.match(line) for line in lines) else None
        heading_stack: list[tuple[int, str]] = []
        body_lines: list[str] = []
        sections: list[tuple[str | None, str, int | None]] = []

        def flush() -> None:
            body = "\n".join(body_lines).strip()
            if body:
                path = " > ".join(title for _, title in heading_stack) or None
                sections.append((path, body, page_number))
            body_lines.clear()

        for line in lines:
            if pagebreak_pattern.match(line):
                flush()
                page_number = (page_number or 0) + 1
                continue
            match = re.match(r"^\s*(#{1,6})\s+(.+?)\s*$", line)
            if not match:
                body_lines.append(line)
                continue
            flush()
            level = len(match.group(1))
            title = match.group(2).strip()
            heading_stack = [item for item in heading_stack if item[0] < level]
            heading_stack.append((level, title))
        flush()
        return sections
