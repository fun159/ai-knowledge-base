import argparse
import json
from pathlib import Path

from sqlalchemy import text

from app.database import engine
from app.evaluation_store import EvaluationCaseStore
from app.rag.adapters.sqlalchemy_repository import SqlAlchemyChunkRepository


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Import a versioned retrieval evaluation dataset.")
    parser.add_argument("dataset", type=Path, help="JSON dataset to import")
    return parser.parse_args()


def load_dataset(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    cases = payload["cases"] if isinstance(payload, dict) else payload
    if not isinstance(cases, list) or not cases:
        raise ValueError("dataset must contain at least one case")
    return cases


def main() -> None:
    args = parse_args()
    raw_cases = load_dataset(args.dataset)
    repository = SqlAlchemyChunkRepository(
        engine,
        include_historical_documents=True,
    )
    store = EvaluationCaseStore(engine)
    source_to_id = {
        (chunk.filename, chunk.chunk_index + 1): chunk.id
        for chunk in repository.list_all()
    }
    existing_by_question = {case["question"]: case for case in store.list_all()}
    created = 0
    updated = 0
    skipped = 0

    for position, raw_case in enumerate(raw_cases, start=1):
        question = str(raw_case["question"]).strip()
        category = str(raw_case.get("category", "fact"))
        answerable = bool(raw_case.get("answerable", True))
        sources = raw_case.get("relevant_sources", [])
        if answerable and not sources:
            raise ValueError(f"case {position} is answerable but has no relevant source")
        if not answerable and sources:
            raise ValueError(f"case {position} is unanswerable but has relevant sources")

        chunk_ids: list[int] = []
        for source in sources:
            key = (str(source["filename"]), int(source["chunk_index"]))
            if key not in source_to_id:
                raise ValueError(
                    f"case {position} references a missing source: {key[0]} chunk {key[1]}"
                )
            chunk_ids.append(source_to_id[key])

        existing = existing_by_question.get(question)
        if existing is None:
            created_case = store.create(
                question,
                chunk_ids,
                category=category,
                answerable=answerable,
            )
            existing_by_question[question] = created_case
            created += 1
            continue

        existing_source_ids = {source["chunk_id"] for source in existing["relevant_sources"]}
        if existing_source_ids != set(chunk_ids):
            raise ValueError(
                f"existing case has different sources and was not overwritten: {question}"
            )
        if existing["category"] != category or bool(existing["answerable"]) != answerable:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE evaluation_cases
                        SET category = :category, answerable = :answerable
                        WHERE id = :case_id
                        """
                    ),
                    {"category": category, "answerable": answerable, "case_id": existing["id"]},
                )
            updated += 1
        else:
            skipped += 1

    print(json.dumps({
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "total": len(raw_cases),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
