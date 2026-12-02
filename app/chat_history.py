import json

from sqlalchemy import Engine, text


class ChatHistoryStore:
    """Persist answer traces while keeping JSON handling behind one interface."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def append(
        self,
        *,
        question: str,
        answer: str,
        citations: list[dict],
        citation_status: str,
        abstained: bool,
        retrieval_mode: str | None,
        model_name: str | None = None,
        retrieval_latency_ms: float | None = None,
        generation_latency_ms: float | None = None,
        total_latency_ms: float | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        retry_count: int = 0,
        knowledge_base_id: int = 1,
    ) -> int:
        with self._engine.begin() as connection:
            result = connection.execute(
                text(
                    """
                    INSERT INTO chat_history (
                        knowledge_base_id,
                        question, answer, citations_json, citation_status,
                        abstained, retrieval_mode, model_name,
                        retrieval_latency_ms, generation_latency_ms,
                        total_latency_ms, prompt_tokens, completion_tokens,
                        retry_count
                    )
                    VALUES (
                        :knowledge_base_id,
                        :question, :answer, :citations_json, :citation_status,
                        :abstained, :retrieval_mode, :model_name,
                        :retrieval_latency_ms, :generation_latency_ms,
                        :total_latency_ms, :prompt_tokens, :completion_tokens,
                        :retry_count
                    )
                    """
                ),
                {
                    "knowledge_base_id": knowledge_base_id,
                    "question": question,
                    "answer": answer,
                    "citations_json": json.dumps(citations, ensure_ascii=False),
                    "citation_status": citation_status,
                    "abstained": abstained,
                    "retrieval_mode": retrieval_mode,
                    "model_name": model_name,
                    "retrieval_latency_ms": retrieval_latency_ms,
                    "generation_latency_ms": generation_latency_ms,
                    "total_latency_ms": total_latency_ms,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "retry_count": retry_count,
                },
            )
        return int(result.lastrowid)

    def list_recent(
        self,
        *,
        limit: int = 20,
        knowledge_base_id: int = 1,
    ) -> list[dict]:
        safe_limit = min(max(limit, 1), 100)
        with self._engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT id, question, answer, citations_json, citation_status,
                           abstained, retrieval_mode, model_name,
                           retrieval_latency_ms, generation_latency_ms,
                           total_latency_ms, prompt_tokens, completion_tokens,
                           retry_count, created_at
                    FROM chat_history
                    WHERE knowledge_base_id = :knowledge_base_id
                    ORDER BY created_at DESC, id DESC
                    LIMIT :limit
                    """
                ),
                {"limit": safe_limit, "knowledge_base_id": knowledge_base_id},
            ).mappings().all()
        history: list[dict] = []
        for row in rows:
            item = dict(row)
            raw_citations = item.pop("citations_json", None)
            try:
                item["citations"] = json.loads(raw_citations) if raw_citations else []
            except (TypeError, json.JSONDecodeError):
                item["citations"] = []
                item["citation_status"] = "corrupt"
            item["abstained"] = bool(item["abstained"])
            item["total_tokens"] = int(item["prompt_tokens"] or 0) + int(
                item["completion_tokens"] or 0
            )
            history.append(item)
        return history
