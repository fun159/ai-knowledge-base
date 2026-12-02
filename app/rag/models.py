from dataclasses import dataclass, field


@dataclass(frozen=True)
class KnowledgeChunk:
    id: int
    document_id: int
    chunk_index: int
    content: str
    filename: str
    heading_path: str | None = None
    page_number: int | None = None
    version_number: int = 1
    document_group_id: str | None = None


@dataclass(frozen=True)
class VectorHit:
    chunk_id: int
    score: float


@dataclass(frozen=True)
class SearchResult:
    chunk: KnowledgeChunk
    score: float
    keyword_rank: int | None = None
    vector_rank: int | None = None
    keyword_score: float | None = None
    vector_score: float | None = None
    reranker_score: float | None = None


@dataclass(frozen=True)
class RerankResponse:
    results: tuple[SearchResult, ...]
    cache_hits: int
    model_evaluations: int


@dataclass(frozen=True)
class RetrievalResponse:
    results: list[SearchResult]
    mode: str
    warning: str | None = None
    diagnostics: dict[str, int | float | str] = field(default_factory=dict)
