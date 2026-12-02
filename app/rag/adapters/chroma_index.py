from collections.abc import Sequence

from app.rag.models import KnowledgeChunk, VectorHit


class ChromaVectorIndex:
    """Chroma adapter with lazy model loading so API startup stays lightweight."""

    def __init__(
        self,
        *,
        persist_path: str,
        model_name: str,
        collection_name: str = "knowledge_chunks_v2",
    ) -> None:
        self._persist_path = persist_path
        self._model_name = model_name
        self._collection_name = collection_name
        self._model = None
        self._collection = None

    def upsert(self, chunks: list[KnowledgeChunk]) -> None:
        if not chunks:
            return
        collection = self._get_collection()
        embeddings = self._encode([chunk.content for chunk in chunks])
        collection.upsert(
            ids=[str(chunk.id) for chunk in chunks],
            documents=[chunk.content for chunk in chunks],
            embeddings=embeddings,
            metadatas=[
                {
                    "document_id": chunk.document_id,
                    "chunk_index": chunk.chunk_index,
                    "filename": chunk.filename,
                    **(
                        {"page_number": chunk.page_number}
                        if chunk.page_number is not None
                        else {}
                    ),
                }
                for chunk in chunks
            ],
        )

    def search(self, query: str, limit: int) -> list[VectorHit]:
        collection = self._get_collection()
        if collection.count() == 0:
            return []
        response = collection.query(
            query_embeddings=self._encode([query]),
            n_results=min(limit, collection.count()),
            include=["distances"],
        )
        ids = response.get("ids", [[]])[0]
        distances = response.get("distances", [[]])[0]
        return [
            VectorHit(chunk_id=int(chunk_id), score=1.0 - float(distance))
            for chunk_id, distance in zip(ids, distances, strict=True)
        ]

    def delete_document(self, document_id: int) -> None:
        self._get_collection().delete(where={"document_id": document_id})

    def _encode(self, texts: Sequence[str]) -> list[list[float]]:
        model = self._get_model()
        vectors = model.encode(list(texts), normalize_embeddings=True)
        return vectors.tolist()

    def _get_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self._model_name)
        return self._model

    def _get_collection(self):
        if self._collection is None:
            import chromadb

            client = chromadb.PersistentClient(path=self._persist_path)
            self._collection = client.get_or_create_collection(
                name=self._collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        return self._collection
