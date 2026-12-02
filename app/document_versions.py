from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import Connection, Engine, text


class DocumentVersionError(ValueError):
    pass


@dataclass(frozen=True)
class DocumentVersion:
    knowledge_base_id: int
    document_group_id: str
    version_number: int
    is_current: bool
    supersedes_document_id: int | None
    version_label: str | None


class DocumentVersionStore:
    """Own document-version invariants behind a small persistence interface."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def prepare_insert(
        self,
        connection: Connection,
        *,
        supersedes_document_id: int | None = None,
        version_label: str | None = None,
        knowledge_base_id: int = 1,
    ) -> DocumentVersion:
        clean_label = self._clean_label(version_label)
        if supersedes_document_id is None:
            return DocumentVersion(
                knowledge_base_id=knowledge_base_id,
                document_group_id=str(uuid4()),
                version_number=1,
                is_current=True,
                supersedes_document_id=None,
                version_label=clean_label,
            )

        target = connection.execute(
            text(
                """
                SELECT id, document_group_id
                FROM documents
                WHERE id = :document_id
                  AND knowledge_base_id = :knowledge_base_id
                """
            ),
            {
                "document_id": supersedes_document_id,
                "knowledge_base_id": knowledge_base_id,
            },
        ).mappings().first()
        if target is None:
            raise DocumentVersionError("要替换的历史文档不存在。")

        group_id = str(target["document_group_id"])
        next_version = int(
            connection.execute(
                text(
                    """
                    SELECT COALESCE(MAX(version_number), 0) + 1
                    FROM documents
                    WHERE document_group_id = :group_id
                    """
                ),
                {"group_id": group_id},
            ).scalar_one()
        )
        connection.execute(
            text(
                """
                UPDATE documents
                SET is_current = FALSE
                WHERE document_group_id = :group_id
                """
            ),
            {"group_id": group_id},
        )
        return DocumentVersion(
            knowledge_base_id=knowledge_base_id,
            document_group_id=group_id,
            version_number=next_version,
            is_current=True,
            supersedes_document_id=supersedes_document_id,
            version_label=clean_label,
        )

    def list_documents(self, knowledge_base_id: int = 1) -> list[dict]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT d.id, d.document_group_id, d.version_number, d.is_current,
                           d.supersedes_document_id, d.version_label, d.filename,
                           d.file_type, d.parser, d.file_size_bytes,
                           d.unresolved_formula_count, d.created_at,
                           COUNT(c.id) AS chunk_count
                    FROM documents d
                    LEFT JOIN document_chunks c ON c.document_id = d.id
                    WHERE d.knowledge_base_id = :knowledge_base_id
                    GROUP BY d.id, d.document_group_id, d.version_number, d.is_current,
                             d.supersedes_document_id, d.version_label, d.filename,
                             d.file_type, d.parser, d.file_size_bytes,
                             d.unresolved_formula_count, d.created_at
                    ORDER BY d.created_at DESC, d.version_number DESC
                    """
                ),
                {"knowledge_base_id": knowledge_base_id},
            ).mappings().all()
        return [dict(row) for row in rows]

    def set_current(self, document_id: int, knowledge_base_id: int = 1) -> dict:
        with self._engine.begin() as connection:
            document = connection.execute(
                text(
                    """
                    SELECT id, document_group_id, version_number, filename
                    FROM documents
                    WHERE id = :document_id
                      AND knowledge_base_id = :knowledge_base_id
                    """
                ),
                {
                    "document_id": document_id,
                    "knowledge_base_id": knowledge_base_id,
                },
            ).mappings().first()
            if document is None:
                raise DocumentVersionError("没有找到该文档版本。")
            connection.execute(
                text(
                    """
                    UPDATE documents
                    SET is_current = CASE WHEN id = :document_id THEN TRUE ELSE FALSE END
                    WHERE document_group_id = :group_id
                    """
                ),
                {
                    "document_id": document_id,
                    "group_id": document["document_group_id"],
                },
            )
        return {
            "document_id": document_id,
            "document_group_id": document["document_group_id"],
            "version_number": document["version_number"],
            "filename": document["filename"],
            "is_current": True,
        }

    @staticmethod
    def _clean_label(label: str | None) -> str | None:
        if label is None:
            return None
        clean = label.strip()
        if not clean:
            return None
        if len(clean) > 100:
            raise DocumentVersionError("版本说明不能超过 100 个字符。")
        return clean
