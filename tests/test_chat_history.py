import unittest

from sqlalchemy import create_engine, text

from app.chat_history import ChatHistoryStore


class ChatHistoryStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://")
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    CREATE TABLE chat_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        knowledge_base_id INTEGER NOT NULL DEFAULT 1,
                        question TEXT NOT NULL,
                        answer TEXT NOT NULL,
                        citations_json TEXT,
                        citation_status VARCHAR(32) NOT NULL,
                        abstained BOOLEAN NOT NULL,
                        retrieval_mode VARCHAR(64),
                        model_name VARCHAR(100),
                        retrieval_latency_ms FLOAT,
                        generation_latency_ms FLOAT,
                        total_latency_ms FLOAT,
                        prompt_tokens INT,
                        completion_tokens INT,
                        retry_count INT NOT NULL DEFAULT 0,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
        self.store = ChatHistoryStore(self.engine)

    def test_round_trips_structured_citations(self) -> None:
        citations = [{"reference": 1, "filename": "report.pdf", "page_number": 3}]

        self.store.append(
            question="结论是什么？",
            answer="结论。[资料 1]",
            citations=citations,
            citation_status="verified",
            abstained=False,
            retrieval_mode="hybrid_rrf_reranked",
            model_name="test-model",
            retrieval_latency_ms=12.5,
            generation_latency_ms=50.0,
            total_latency_ms=62.5,
            prompt_tokens=100,
            completion_tokens=20,
            retry_count=1,
        )

        history = self.store.list_recent()

        self.assertEqual(history[0]["citations"], citations)
        self.assertEqual(history[0]["citation_status"], "verified")
        self.assertFalse(history[0]["abstained"])
        self.assertEqual(history[0]["total_tokens"], 120)
        self.assertEqual(history[0]["retry_count"], 1)


if __name__ == "__main__":
    unittest.main()
