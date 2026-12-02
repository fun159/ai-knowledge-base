from sqlalchemy import Engine, bindparam, text

from app.rag.evaluation import RetrievalCase


class EvaluationCaseStore:
    """Persist human-labelled retrieval questions separately from evaluation logic."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def create(
        self,
        question: str,
        chunk_ids: list[int],
        *,
        category: str = "fact",
        answerable: bool = True,
        knowledge_base_id: int = 1,
    ) -> dict:
        unique_chunk_ids = list(dict.fromkeys(chunk_ids))
        lookup = text(
            """
            SELECT c.id
            FROM document_chunks c
            JOIN documents d ON d.id = c.document_id
            WHERE c.id IN :chunk_ids
              AND d.knowledge_base_id = :knowledge_base_id
            """
        ).bindparams(bindparam("chunk_ids", expanding=True))
        with self._engine.begin() as connection:
            existing_ids = set()
            if unique_chunk_ids:
                existing_ids = set(connection.execute(
                    lookup,
                    {
                        "chunk_ids": unique_chunk_ids,
                        "knowledge_base_id": knowledge_base_id,
                    },
                ).scalars())
            missing_ids = set(unique_chunk_ids) - existing_ids
            if missing_ids:
                missing = ", ".join(str(item) for item in sorted(missing_ids))
                raise ValueError(f"找不到文本块：{missing}")
            result = connection.execute(
                text(
                    """
                    INSERT INTO evaluation_cases (
                        knowledge_base_id, question, category, answerable
                    )
                    VALUES (
                        :knowledge_base_id, :question, :category, :answerable
                    )
                    """
                ),
                {
                    "question": question.strip(),
                    "knowledge_base_id": knowledge_base_id,
                    "category": category,
                    "answerable": answerable,
                },
            )
            case_id = int(result.lastrowid)
            if unique_chunk_ids:
                connection.execute(
                    text(
                        """
                        INSERT INTO evaluation_case_sources (case_id, chunk_id)
                        VALUES (:case_id, :chunk_id)
                        """
                    ),
                    [
                        {"case_id": case_id, "chunk_id": chunk_id}
                        for chunk_id in unique_chunk_ids
                    ],
                )
        return self.get(case_id, knowledge_base_id=knowledge_base_id)

    def get(self, case_id: int, *, knowledge_base_id: int = 1) -> dict | None:
        return next(
            (
                case
                for case in self.list_all(knowledge_base_id=knowledge_base_id)
                if case["id"] == case_id
            ),
            None,
        )

    def list_all(self, *, knowledge_base_id: int = 1) -> list[dict]:
        with self._engine.connect() as connection:
            case_rows = connection.execute(
                text(
                    """
                    SELECT id, question, category, answerable, created_at
                    FROM evaluation_cases
                    WHERE knowledge_base_id = :knowledge_base_id
                    ORDER BY id
                    """
                ),
                {"knowledge_base_id": knowledge_base_id},
            ).mappings().all()
            source_rows = connection.execute(
                text(
                    """
                    SELECT s.case_id, c.id AS chunk_id, c.chunk_index,
                           c.document_id, d.filename
                    FROM evaluation_case_sources s
                    JOIN document_chunks c ON c.id = s.chunk_id
                    JOIN documents d ON d.id = c.document_id
                    JOIN evaluation_cases e ON e.id = s.case_id
                    WHERE e.knowledge_base_id = :knowledge_base_id
                    ORDER BY s.case_id, c.id
                    """
                ),
                {"knowledge_base_id": knowledge_base_id},
            ).mappings().all()

        sources_by_case: dict[int, list[dict]] = {}
        for source in source_rows:
            item = dict(source)
            item["chunk_index"] += 1
            sources_by_case.setdefault(item.pop("case_id"), []).append(item)
        return [
            {
                **dict(case),
                "relevant_sources": sources_by_case.get(case["id"], []),
            }
            for case in case_rows
        ]

    def delete(self, case_id: int, *, knowledge_base_id: int = 1) -> bool:
        with self._engine.begin() as connection:
            result = connection.execute(
                text(
                    """
                    DELETE FROM evaluation_cases
                    WHERE id = :case_id AND knowledge_base_id = :knowledge_base_id
                    """
                ),
                {"case_id": case_id, "knowledge_base_id": knowledge_base_id},
            )
        return result.rowcount > 0

    def as_retrieval_cases(self, *, knowledge_base_id: int = 1) -> list[RetrievalCase]:
        return [
            RetrievalCase(
                question=case["question"],
                relevant_chunk_ids=frozenset(
                    source["chunk_id"] for source in case["relevant_sources"]
                ),
                category=case["category"],
                answerable=bool(case["answerable"]),
            )
            for case in self.list_all(knowledge_base_id=knowledge_base_id)
        ]

    def source_document_ids(self, knowledge_base_id: int | None = None) -> set[int]:
        with self._engine.connect() as connection:
            return set(
                connection.execute(
                    text(
                        """
                        SELECT DISTINCT c.document_id
                        FROM evaluation_case_sources s
                        JOIN document_chunks c ON c.id = s.chunk_id
                        JOIN evaluation_cases e ON e.id = s.case_id
                        WHERE (:knowledge_base_id IS NULL OR e.knowledge_base_id = :knowledge_base_id)
                        """
                    ),
                {"knowledge_base_id": knowledge_base_id},
            ).scalars()
            )
