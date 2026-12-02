import unittest
from pathlib import Path

from sqlalchemy import create_engine, text

from app.rag.adapters.sqlalchemy_repository import SqlAlchemyChunkRepository
from tools.evaluate_retrieval import load_cases, relevant_document_ids


class EvaluationVersionResolutionTests(unittest.TestCase):
    def test_legacy_dataset_resolves_to_earliest_document_version(self) -> None:
        engine = create_engine("sqlite://")
        with engine.begin() as connection:
            connection.execute(text(DOCUMENT_SCHEMA))
            connection.execute(text(CHUNK_SCHEMA))
            connection.execute(
                text(
                    """
                    INSERT INTO documents (
                        id, document_group_id, version_number, is_current,
                        filename, file_type, parser, file_size_bytes, content
                    ) VALUES
                        (1, 'group-a', 1, FALSE, 'guide.pdf', 'application/pdf', 'fake', 10, 'old'),
                        (2, 'group-a', 2, TRUE, 'guide.pdf', 'application/pdf', 'fake', 12, 'new')
                    """
                )
            )
            connection.execute(
                text(
                    """
                    INSERT INTO document_chunks (id, document_id, chunk_index, content) VALUES
                        (10, 1, 0, 'old chunk'),
                        (20, 2, 0, 'new chunk')
                    """
                )
            )
        repository = SqlAlchemyChunkRepository(
            engine,
            include_historical_documents=True,
        )
        dataset = Path("tests/fixtures/versioned_evaluation.json")
        cases = load_cases(dataset, repository)

        self.assertEqual(cases[0].relevant_chunk_ids, frozenset({10}))
        self.assertEqual(relevant_document_ids(cases, repository), frozenset({1}))


DOCUMENT_SCHEMA = """
CREATE TABLE documents (
    id INTEGER PRIMARY KEY,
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
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""

CHUNK_SCHEMA = """
CREATE TABLE document_chunks (
    id INTEGER PRIMARY KEY,
    document_id BIGINT NOT NULL,
    chunk_index INT NOT NULL,
    page_number INT,
    heading_path VARCHAR(1000),
    content TEXT NOT NULL
)
"""


if __name__ == "__main__":
    unittest.main()
