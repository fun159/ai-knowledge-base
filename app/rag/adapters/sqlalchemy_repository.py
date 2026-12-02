from collections.abc import Callable, Collection

from sqlalchemy import Engine, bindparam, text

from app.rag.models import KnowledgeChunk


class SqlAlchemyChunkRepository:
    def __init__(
        self,
        engine: Engine,
        *,
        include_historical_documents: bool = False,
        document_ids_provider: Callable[[], Collection[int]] | None = None,
    ) -> None:
        self._engine = engine
        self._include_historical_documents = include_historical_documents
        self._document_ids_provider = document_ids_provider

    def list_all(self, knowledge_base_id: int | None = None) -> list[KnowledgeChunk]:
        return self._query(knowledge_base_id=knowledge_base_id)

    def list_by_document(self, document_id: int) -> list[KnowledgeChunk]:
        return self._query(document_id=document_id)

    def _query(
        self,
        document_id: int | None = None,
        knowledge_base_id: int | None = None,
    ) -> list[KnowledgeChunk]:
        filters: list[str] = []
        parameters: dict[str, object] = {}
        if document_id is not None:
            filters.append("c.document_id = :document_id")
            parameters["document_id"] = document_id
        elif self._document_ids_provider is not None:
            document_ids = sorted(set(self._document_ids_provider()))
            if document_ids:
                filters.append("c.document_id IN :document_ids")
                parameters["document_ids"] = document_ids
            else:
                filters.append("1 = 0")
            if knowledge_base_id is not None:
                filters.append("d.knowledge_base_id = :knowledge_base_id")
                parameters["knowledge_base_id"] = knowledge_base_id
        else:
            if knowledge_base_id is not None:
                filters.append("d.knowledge_base_id = :knowledge_base_id")
                parameters["knowledge_base_id"] = knowledge_base_id
            if not self._include_historical_documents:
                filters.append("d.is_current = TRUE")
        where_clause = f"WHERE {' AND '.join(filters)}" if filters else ""
        statement = text(
            f"""
            SELECT c.id, c.document_id, c.chunk_index, c.content, d.filename,
                   c.heading_path, c.page_number, d.version_number,
                   d.document_group_id
            FROM document_chunks c
            JOIN documents d ON d.id = c.document_id
            {where_clause}
            ORDER BY d.created_at DESC, c.document_id, c.chunk_index
            """
        )
        if "document_ids" in parameters:
            statement = statement.bindparams(bindparam("document_ids", expanding=True))
        with self._engine.connect() as connection:
            rows = connection.execute(statement, parameters).mappings().all()
        return [KnowledgeChunk(**dict(row)) for row in rows]
