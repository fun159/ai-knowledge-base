from typing import Protocol

from app.rag.models import KnowledgeChunk, RerankResponse, SearchResult, VectorHit


class ChunkRepository(Protocol):
    def list_all(self, knowledge_base_id: int | None = None) -> list[KnowledgeChunk]: ...

    def list_by_document(self, document_id: int) -> list[KnowledgeChunk]: ...


class VectorIndex(Protocol):
    def upsert(self, chunks: list[KnowledgeChunk]) -> None: ...

    def search(self, query: str, limit: int) -> list[VectorHit]: ...

    def delete_document(self, document_id: int) -> None: ...


class Reranker(Protocol):
    def rerank(
        self,
        query: str,
        candidates: list[SearchResult],
        limit: int,
    ) -> RerankResponse: ...
