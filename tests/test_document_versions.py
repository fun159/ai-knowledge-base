import unittest

from sqlalchemy import create_engine, text

from app.document_versions import DocumentVersionError, DocumentVersionStore
from app.rag.adapters.sqlalchemy_repository import SqlAlchemyChunkRepository
from app.rag.knowledge_base import KnowledgeBase
from app.rag.models import VectorHit


class CrossKnowledgeBaseVectorIndex:
    def search(self, query: str, limit: int) -> list[VectorHit]:
        return [VectorHit(chunk_id=30, score=0.99), VectorHit(chunk_id=20, score=0.8)]

    def upsert(self, chunks) -> None:
        pass

    def delete_document(self, document_id: int) -> None:
        pass


class DocumentVersionStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://")
        with self.engine.begin() as connection:
            connection.execute(text(DOCUMENT_SCHEMA))
            connection.execute(text(CHUNK_SCHEMA))
            connection.execute(
                text(
                    """
                    INSERT INTO documents (
                        id, knowledge_base_id, document_group_id, version_number, is_current,
                        filename, file_type, parser, file_size_bytes, content
                    ) VALUES
                        (1, 1, 'group-a', 1, FALSE, 'guide-v1.pdf', 'application/pdf', 'fake', 10, 'old'),
                        (2, 1, 'group-a', 2, TRUE, 'guide-v2.pdf', 'application/pdf', 'fake', 12, 'new'),
                        (3, 2, 'group-b', 1, TRUE, 'policy.pdf', 'application/pdf', 'fake', 8, 'policy')
                    """
                )
            )
            connection.execute(
                text(
                    """
                    INSERT INTO document_chunks (id, document_id, chunk_index, content) VALUES
                        (10, 1, 0, 'old chunk'),
                        (20, 2, 0, 'new chunk'),
                        (30, 3, 0, 'policy chunk')
                    """
                )
            )
        self.store = DocumentVersionStore(self.engine)

    def test_set_current_rolls_back_without_deleting_history(self) -> None:
        result = self.store.set_current(1)

        with self.engine.connect() as connection:
            rows = connection.execute(
                text("SELECT id, is_current FROM documents WHERE document_group_id = 'group-a' ORDER BY id")
            ).all()

        self.assertEqual(result["version_number"], 1)
        self.assertEqual([(row[0], bool(row[1])) for row in rows], [(1, True), (2, False)])

    def test_set_current_rejects_unknown_document(self) -> None:
        with self.assertRaises(DocumentVersionError):
            self.store.set_current(999)

    def test_main_repository_only_lists_current_documents(self) -> None:
        repository = SqlAlchemyChunkRepository(self.engine)

        self.assertEqual([chunk.id for chunk in repository.list_all()], [20, 30])
        self.assertEqual([chunk.id for chunk in repository.list_by_document(1)], [10])

    def test_repository_isolates_knowledge_bases(self) -> None:
        repository = SqlAlchemyChunkRepository(self.engine)

        self.assertEqual([chunk.id for chunk in repository.list_all(1)], [20])
        self.assertEqual([chunk.id for chunk in repository.list_all(2)], [30])

    def test_vector_hits_from_another_knowledge_base_are_discarded(self) -> None:
        knowledge_base = KnowledgeBase(
            SqlAlchemyChunkRepository(self.engine),
            CrossKnowledgeBaseVectorIndex(),
        )

        response = knowledge_base.search("new chunk", knowledge_base_id=1)

        self.assertIn(20, [result.chunk.id for result in response.results])
        self.assertNotIn(30, [result.chunk.id for result in response.results])

    def test_evaluation_repository_can_include_historical_documents(self) -> None:
        repository = SqlAlchemyChunkRepository(
            self.engine,
            include_historical_documents=True,
        )

        self.assertEqual([chunk.id for chunk in repository.list_all()], [10, 20, 30])

    def test_dynamic_evaluation_scope_uses_only_labelled_document_versions(self) -> None:
        selected_document_ids = {1}
        repository = SqlAlchemyChunkRepository(
            self.engine,
            include_historical_documents=True,
            document_ids_provider=lambda: selected_document_ids,
        )

        self.assertEqual([chunk.id for chunk in repository.list_all()], [10])
        selected_document_ids.clear()
        selected_document_ids.add(2)
        self.assertEqual([chunk.id for chunk in repository.list_all()], [20])


DOCUMENT_SCHEMA = """
CREATE TABLE documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    knowledge_base_id INTEGER NOT NULL DEFAULT 1,
    document_group_id CHAR(36) NOT NULL,
    version_number INT NOT NULL,
    is_current BOOLEAN NOT NULL,
    supersedes_document_id BIGINT,
    version_label VARCHAR(100),
    filename VARCHAR(255) NOT NULL,
    file_type VARCHAR(100) NOT NULL,
    parser VARCHAR(32) NOT NULL,
    file_size_bytes BIGINT NOT NULL,
    unresolved_formula_count INT NOT NULL DEFAULT 0,
    content TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (document_group_id, version_number)
)
"""

CHUNK_SCHEMA = """
CREATE TABLE document_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id BIGINT NOT NULL,
    chunk_index INT NOT NULL,
    page_number INT,
    heading_path VARCHAR(1000),
    content TEXT NOT NULL
)
"""


if __name__ == "__main__":
    unittest.main()
