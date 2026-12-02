from math import ceil

from sqlalchemy import Engine, text


class GenerationEvaluationStore:
    """Own human answer labels and aggregate automatic and manual metrics."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def upsert(
        self,
        *,
        chat_id: int,
        faithfulness_score: int,
        completeness_score: int,
        citation_correct: bool,
        hallucination: bool,
        notes: str,
        knowledge_base_id: int = 1,
    ) -> dict:
        if faithfulness_score not in range(1, 6) or completeness_score not in range(1, 6):
            raise ValueError("忠实度与完整性评分必须在 1 到 5 之间。")
        cleaned_notes = notes.strip()
        if len(cleaned_notes) > 2000:
            raise ValueError("评测备注不能超过 2000 个字符。")

        with self._engine.begin() as connection:
            chat_exists = connection.execute(
                text(
                    """
                    SELECT 1 FROM chat_history
                    WHERE id = :chat_id AND knowledge_base_id = :knowledge_base_id
                    """
                ),
                {"chat_id": chat_id, "knowledge_base_id": knowledge_base_id},
            ).scalar_one_or_none()
            if chat_exists is None:
                raise ValueError(f"找不到问答记录：{chat_id}")
            evaluation_id = connection.execute(
                text("SELECT id FROM answer_evaluations WHERE chat_id = :chat_id"),
                {"chat_id": chat_id},
            ).scalar_one_or_none()
            parameters = {
                "chat_id": chat_id,
                "faithfulness_score": faithfulness_score,
                "completeness_score": completeness_score,
                "citation_correct": citation_correct,
                "hallucination": hallucination,
                "notes": cleaned_notes or None,
            }
            if evaluation_id is None:
                result = connection.execute(
                    text(
                        """
                        INSERT INTO answer_evaluations (
                            chat_id, faithfulness_score, completeness_score,
                            citation_correct, hallucination, notes
                        ) VALUES (
                            :chat_id, :faithfulness_score, :completeness_score,
                            :citation_correct, :hallucination, :notes
                        )
                        """
                    ),
                    parameters,
                )
                evaluation_id = int(result.lastrowid)
            else:
                connection.execute(
                    text(
                        """
                        UPDATE answer_evaluations
                        SET faithfulness_score = :faithfulness_score,
                            completeness_score = :completeness_score,
                            citation_correct = :citation_correct,
                            hallucination = :hallucination,
                            notes = :notes,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE chat_id = :chat_id
                        """
                    ),
                    parameters,
                )
        return self.get(int(evaluation_id), knowledge_base_id=knowledge_base_id)

    def get(self, evaluation_id: int, *, knowledge_base_id: int = 1) -> dict:
        match = next(
            (
                item
                for item in self.list_all(knowledge_base_id=knowledge_base_id)
                if item["id"] == evaluation_id
            ),
            None,
        )
        if match is None:
            raise ValueError(f"找不到回答评测：{evaluation_id}")
        return match

    def list_all(self, *, knowledge_base_id: int = 1) -> list[dict]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT e.id, e.chat_id, e.faithfulness_score,
                           e.completeness_score, e.citation_correct,
                           e.hallucination, e.notes, e.created_at, e.updated_at,
                           h.question, h.answer, h.citation_status, h.abstained
                    FROM answer_evaluations e
                    JOIN chat_history h ON h.id = e.chat_id
                    WHERE h.knowledge_base_id = :knowledge_base_id
                    ORDER BY e.updated_at DESC, e.id DESC
                    """
                ),
                {"knowledge_base_id": knowledge_base_id},
            ).mappings().all()
        evaluations = []
        for row in rows:
            item = dict(row)
            item["citation_correct"] = bool(item["citation_correct"])
            item["hallucination"] = bool(item["hallucination"])
            item["abstained"] = bool(item["abstained"])
            evaluations.append(item)
        return evaluations

    def summary(self, *, knowledge_base_id: int = 1) -> dict:
        with self._engine.connect() as connection:
            traces = connection.execute(
                text(
                    """
                    SELECT citation_status, abstained, total_latency_ms,
                           prompt_tokens, completion_tokens
                    FROM chat_history
                    WHERE citation_status <> 'legacy'
                      AND knowledge_base_id = :knowledge_base_id
                    """
                ),
                {"knowledge_base_id": knowledge_base_id},
            ).mappings().all()
            labels = connection.execute(
                text(
                    """
                    SELECT faithfulness_score, completeness_score,
                           citation_correct, hallucination
                    FROM answer_evaluations
                    JOIN chat_history h ON h.id = answer_evaluations.chat_id
                    WHERE h.knowledge_base_id = :knowledge_base_id
                    """
                ),
                {"knowledge_base_id": knowledge_base_id},
            ).mappings().all()

        trace_count = len(traces)
        answered = [row for row in traces if not bool(row["abstained"])]
        verified_count = sum(row["citation_status"] == "verified" for row in answered)
        abstained_count = sum(bool(row["abstained"]) for row in traces)
        safe_count = sum(
            bool(row["abstained"]) or row["citation_status"] == "verified"
            for row in traces
        )
        latencies = [
            float(row["total_latency_ms"])
            for row in traces
            if row["total_latency_ms"] is not None
        ]
        total_tokens = sum(
            int(row["prompt_tokens"] or 0) + int(row["completion_tokens"] or 0)
            for row in traces
        )
        faithfulness = [int(row["faithfulness_score"]) for row in labels]
        completeness = [int(row["completeness_score"]) for row in labels]
        citation_correct = sum(bool(row["citation_correct"]) for row in labels)
        hallucinations = sum(bool(row["hallucination"]) for row in labels)

        return {
            "trace_count": trace_count,
            "answered_count": len(answered),
            "abstained_count": abstained_count,
            "verified_citation_rate": self._ratio(verified_count, len(answered)),
            "safe_response_rate": self._ratio(safe_count, trace_count),
            "abstention_rate": self._ratio(abstained_count, trace_count),
            "average_total_latency_ms": self._average(latencies),
            "p95_total_latency_ms": self._percentile_95(latencies),
            "total_tokens": total_tokens,
            "average_tokens": self._ratio(total_tokens, trace_count),
            "human_evaluation_count": len(labels),
            "average_faithfulness_score": self._average(faithfulness),
            "average_completeness_score": self._average(completeness),
            "citation_accuracy": self._ratio(citation_correct, len(labels)),
            "hallucination_rate": self._ratio(hallucinations, len(labels)),
        }

    @staticmethod
    def _ratio(numerator: int | float, denominator: int) -> float | None:
        return numerator / denominator if denominator else None

    @staticmethod
    def _average(values: list[int | float]) -> float | None:
        return sum(values) / len(values) if values else None

    @staticmethod
    def _percentile_95(values: list[float]) -> float | None:
        if not values:
            return None
        ordered = sorted(values)
        return ordered[max(0, ceil(len(ordered) * 0.95) - 1)]
