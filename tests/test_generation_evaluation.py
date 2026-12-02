import unittest

from sqlalchemy import create_engine, text

from app.generation_evaluation import GenerationEvaluationStore


class GenerationEvaluationStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://")
        with self.engine.begin() as connection:
            for statement in SCHEMA:
                connection.execute(text(statement))
            connection.execute(
                text(
                    """
                    INSERT INTO chat_history (
                        id, knowledge_base_id, question, answer, citation_status, abstained,
                        total_latency_ms, prompt_tokens, completion_tokens
                    ) VALUES
                        (1, 1, 'q1', 'a1', 'verified', 0, 100, 100, 20),
                        (2, 1, 'q2', 'a2', 'abstained', 1, 30, 0, 0),
                        (3, 1, 'q3', 'a3', 'invalid', 0, 120, 80, 20)
                    """
                )
            )
        self.store = GenerationEvaluationStore(self.engine)

    def test_upserts_human_labels_and_aggregates_quality_metrics(self) -> None:
        self.store.upsert(
            chat_id=1,
            faithfulness_score=5,
            completeness_score=4,
            citation_correct=True,
            hallucination=False,
            notes="证据充分",
        )
        self.store.upsert(
            chat_id=3,
            faithfulness_score=2,
            completeness_score=2,
            citation_correct=False,
            hallucination=True,
            notes="存在编造",
        )
        self.store.upsert(
            chat_id=1,
            faithfulness_score=4,
            completeness_score=4,
            citation_correct=True,
            hallucination=False,
            notes="复核后调整",
        )

        summary = self.store.summary()

        self.assertEqual(len(self.store.list_all()), 2)
        self.assertEqual(summary["trace_count"], 3)
        self.assertEqual(summary["answered_count"], 2)
        self.assertAlmostEqual(summary["verified_citation_rate"], 0.5)
        self.assertAlmostEqual(summary["safe_response_rate"], 2 / 3)
        self.assertAlmostEqual(summary["abstention_rate"], 1 / 3)
        self.assertEqual(summary["p95_total_latency_ms"], 120)
        self.assertEqual(summary["total_tokens"], 220)
        self.assertEqual(summary["human_evaluation_count"], 2)
        self.assertEqual(summary["average_faithfulness_score"], 3.0)
        self.assertEqual(summary["average_completeness_score"], 3.0)
        self.assertEqual(summary["citation_accuracy"], 0.5)
        self.assertEqual(summary["hallucination_rate"], 0.5)

    def test_rejects_unknown_chat_and_invalid_scores(self) -> None:
        with self.assertRaisesRegex(ValueError, "找不到问答记录"):
            self.store.upsert(
                chat_id=999,
                faithfulness_score=5,
                completeness_score=5,
                citation_correct=True,
                hallucination=False,
                notes="",
            )
        with self.assertRaisesRegex(ValueError, "1 到 5"):
            self.store.upsert(
                chat_id=1,
                faithfulness_score=0,
                completeness_score=5,
                citation_correct=True,
                hallucination=False,
                notes="",
            )


SCHEMA = [
    """
    CREATE TABLE chat_history (
        id INTEGER PRIMARY KEY,
        knowledge_base_id INTEGER NOT NULL DEFAULT 1,
        question TEXT NOT NULL,
        answer TEXT NOT NULL,
        citation_status VARCHAR(32) NOT NULL,
        abstained BOOLEAN NOT NULL,
        total_latency_ms FLOAT,
        prompt_tokens INT,
        completion_tokens INT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE answer_evaluations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL UNIQUE,
        faithfulness_score INT NOT NULL,
        completeness_score INT NOT NULL,
        citation_correct BOOLEAN NOT NULL,
        hallucination BOOLEAN NOT NULL,
        notes VARCHAR(2000),
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
]


if __name__ == "__main__":
    unittest.main()
