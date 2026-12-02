import re
from dataclasses import dataclass

from app.rag.models import SearchResult


_CITATION_PATTERN = re.compile(r"\[资料\s*(\d+)\s*\]")
_ABSTENTION_MARKERS = (
    "资料中没有足够信息",
    "证据相关性不足",
    "无法可靠回答",
)


@dataclass(frozen=True)
class CitationEvidence:
    reference: int
    chunk_id: int
    document_id: int
    filename: str
    chunk_index: int
    page_number: int | None
    heading_path: str | None
    content: str
    score: float
    keyword_rank: int | None
    vector_rank: int | None
    reranker_score: float | None
    keyword_score: float | None
    vector_score: float | None

    @property
    def locator(self) -> str:
        parts: list[str] = []
        if self.page_number is not None:
            parts.append(f"第 {self.page_number} 页")
        if self.heading_path:
            parts.append(self.heading_path)
        if not parts:
            parts.append(f"第 {self.chunk_index} 段")
        return "，".join(parts)

    def as_response(self, *, cited: bool) -> dict:
        return {
            "reference": self.reference,
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "filename": self.filename,
            "chunk_index": self.chunk_index,
            "page_number": self.page_number,
            "heading_path": self.heading_path,
            "content": self.content,
            "locator": self.locator,
            "cited": cited,
            "score": self.score,
            "keyword_rank": self.keyword_rank,
            "vector_rank": self.vector_rank,
            "reranker_score": self.reranker_score,
            "keyword_score": self.keyword_score,
            "vector_score": self.vector_score,
        }


@dataclass(frozen=True)
class CitationValidation:
    answer: str
    status: str
    references: tuple[int, ...]
    invalid_references: tuple[int, ...]
    cited_evidence: tuple[CitationEvidence, ...]
    abstained: bool = False


@dataclass(frozen=True)
class CitationContext:
    evidence: tuple[CitationEvidence, ...]

    @classmethod
    def from_results(
        cls,
        results: list[SearchResult],
        *,
        limit: int = 3,
    ) -> "CitationContext":
        if limit <= 0:
            raise ValueError("citation evidence limit must be positive")
        evidence = tuple(
            CitationEvidence(
                reference=reference,
                chunk_id=result.chunk.id,
                document_id=result.chunk.document_id,
                filename=result.chunk.filename,
                chunk_index=result.chunk.chunk_index + 1,
                page_number=result.chunk.page_number,
                heading_path=result.chunk.heading_path,
                content=result.chunk.content,
                score=result.score,
                keyword_rank=result.keyword_rank,
                vector_rank=result.vector_rank,
                reranker_score=result.reranker_score,
                keyword_score=result.keyword_score,
                vector_score=result.vector_score,
            )
            for reference, result in enumerate(results[:limit], start=1)
        )
        return cls(evidence=evidence)

    @property
    def prompt(self) -> str:
        return "\n\n".join(
            f"[资料 {item.reference}] 文件：{item.filename}（{item.locator}）\n{item.content}"
            for item in self.evidence
        )

    def validate(self, answer: str) -> CitationValidation:
        normalized = _CITATION_PATTERN.sub(
            lambda match: f"[资料 {int(match.group(1))}]",
            answer.strip(),
        )
        if any(marker in normalized for marker in _ABSTENTION_MARKERS):
            return CitationValidation(
                answer=normalized,
                status="abstained",
                references=(),
                invalid_references=(),
                cited_evidence=(),
                abstained=True,
            )

        available = {item.reference: item for item in self.evidence}
        seen: list[int] = []
        invalid: list[int] = []
        for match in _CITATION_PATTERN.finditer(normalized):
            reference = int(match.group(1))
            target = seen if reference in available else invalid
            if reference not in target:
                target.append(reference)

        cited = tuple(available[reference] for reference in seen)
        if invalid:
            status = "invalid"
        elif not seen:
            status = "missing"
        else:
            status = "verified"
        return CitationValidation(
            answer=normalized,
            status=status,
            references=tuple(seen),
            invalid_references=tuple(invalid),
            cited_evidence=cited,
        )
