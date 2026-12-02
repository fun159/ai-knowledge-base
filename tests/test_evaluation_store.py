import unittest

from sqlalchemy import create_engine, text

from app.evaluation_store import EvaluationCaseStore


class EvaluationCaseStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://")
        with self.engine.begin() as connection:
            for statement in SCHEMA:
                connection.execute(text(statement))
            connection.execute(
                text(
                    """
                    INSERT INTO documents (id, knowledge_base_id, filename, created_at)
                    VALUES (1, 1, 'paper.pdf', CURRENT_TIMESTAMP)
                    """
                )
            )
            connection.execute(
                text(
                    """
                    INSERT INTO document_chunks (id, document_id, chunk_index, content)
                    VALUES (10, 1, 0, 'first'), (11, 1, 1, 'second')
                    """
                )
            )
        self.store = EvaluationCaseStore(self.engine)

    def test_create_list_convert_and_delete_case(self) -> None:
        created = self.store.create("这篇论文研究什么？", [10, 11, 10])

        self.assertEqual(created["question"], "这篇论文研究什么？")
        self.assertEqual(len(created["relevant_sources"]), 2)
        self.assertEqual(created["relevant_sources"][0]["chunk_index"], 1)
        retrieval_cases = self.store.as_retrieval_cases()
        self.assertEqual(retrieval_cases[0].relevant_chunk_ids, frozenset({10, 11}))
        self.assertTrue(self.store.delete(created["id"]))
        self.assertEqual(self.store.list_all(), [])

    def test_rejects_missing_chunk(self) -> None:
        with self.assertRaisesRegex(ValueError, "999"):
            self.store.create("不存在的文本块", [999])

    def test_stores_an_unanswerable_case_without_sources(self) -> None:
        created = self.store.create(
            "论文使用了哪一款 GPU？",
            [],
            category="unanswerable",
            answerable=False,
        )

        self.assertFalse(created["answerable"])
        self.assertEqual(created["category"], "unanswerable")
        self.assertEqual(created["relevant_sources"], [])


SCHEMA = [
    "CREATE TABLE documents (id INTEGER PRIMARY KEY, knowledge_base_id INTEGER NOT NULL DEFAULT 1, filename TEXT, created_at TIMESTAMP)",
    """
    CREATE TABLE document_chunks (
        id INTEGER PRIMARY KEY,
        document_id INTEGER,
        chunk_index INTEGER,
        content TEXT
    )
    """,
    """
    CREATE TABLE evaluation_cases (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        knowledge_base_id INTEGER NOT NULL DEFAULT 1,
        question TEXT NOT NULL,
        category VARCHAR(32) NOT NULL DEFAULT 'fact',
        answerable BOOLEAN NOT NULL DEFAULT TRUE,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE evaluation_case_sources (
        case_id INTEGER NOT NULL,
        chunk_id INTEGER NOT NULL,
        PRIMARY KEY (case_id, chunk_id),
        FOREIGN KEY (case_id) REFERENCES evaluation_cases(id) ON DELETE CASCADE,
        FOREIGN KEY (chunk_id) REFERENCES document_chunks(id) ON DELETE CASCADE
    )
    """,
]


if __name__ == "__main__":
    unittest.main()
