import argparse
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from app.config import settings
from app.database import engine
from app.rag.adapters.sqlalchemy_repository import SqlAlchemyChunkRepository
from app.rag.dataset_split import select_split
from app.rag.evaluation_dataset import read_evaluation_dataset
from app.rag.evaluation import RetrievalCase, evaluate_retrieval
from app.rag.runtime import create_knowledge_base
from app.rag.retrieval_tuning import RetrievalTuning


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate knowledge-base retrieval.")
    parser.add_argument("dataset", type=Path, help="JSON dataset with labelled relevant sources")
    parser.add_argument("--k", type=int, default=5, help="Evaluate the top-k results")
    parser.add_argument(
        "--mode",
        choices=("keyword", "hybrid", "reranked", "compare"),
        default="compare",
        help="Evaluate one retriever or compare keyword, hybrid, and reranked retrieval",
    )
    parser.add_argument(
        "--skip-reindex",
        action="store_true",
        help="Use the existing vector index instead of rebuilding document entries",
    )
    parser.add_argument(
        "--summary-only",
        action="store_true",
        help="Omit per-case details from the JSON report",
    )
    parser.add_argument(
        "--split",
        choices=("all", "calibration", "test"),
        default="all",
        help="Evaluate all cases or one deterministic stratified split",
    )
    parser.add_argument("--calibration-fraction", type=float, default=0.7)
    parser.add_argument("--split-seed", default="20261027")
    parser.add_argument(
        "--disable-answerability-guard",
        action="store_true",
        help="Measure the same split without abstention for a preservation baseline",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate dataset sources and labels without running retrieval",
    )
    parser.add_argument(
        "--profile",
        choices=("baseline", "idf", "expanded", "optimized"),
        default="optimized",
        help="Run a reproducible retrieval ablation profile",
    )
    return parser.parse_args()


def tuning_for_profile(profile: str) -> RetrievalTuning:
    if profile == "baseline":
        return RetrievalTuning.baseline()
    if profile == "idf":
        return RetrievalTuning(
            candidate_multiplier=3,
            keyword_idf_enabled=True,
            query_expansion_enabled=False,
            neighbor_expansion_radius=0,
        )
    if profile == "expanded":
        return RetrievalTuning(
            candidate_multiplier=3,
            keyword_idf_enabled=True,
            query_expansion_enabled=True,
            neighbor_expansion_radius=0,
        )
    return RetrievalTuning(
        candidate_multiplier=settings.rag_candidate_multiplier,
        keyword_idf_enabled=settings.keyword_idf_enabled,
        query_expansion_enabled=settings.query_expansion_enabled,
        neighbor_expansion_radius=settings.neighbor_expansion_radius,
        neighbor_score_decay=settings.neighbor_score_decay,
    )


def load_cases(dataset: Path, repository: SqlAlchemyChunkRepository) -> list[RetrievalCase]:
    definition = read_evaluation_dataset(dataset)
    raw_cases = definition.cases
    chunks = repository.list_all()
    source_candidates: dict[tuple[str, int], list] = {}
    for chunk in chunks:
        source_candidates.setdefault(
            (chunk.filename, chunk.chunk_index + 1),
            [],
        ).append(chunk)

    cases: list[RetrievalCase] = []
    for position, raw_case in enumerate(raw_cases, start=1):
        relevant_ids: set[int] = set()
        for source in raw_case["relevant_sources"]:
            key = (source["filename"], int(source["chunk_index"]))
            candidates = source_candidates.get(key, [])
            requested_version = source.get(
                "version_number",
                definition.metadata.get("document_version_number"),
            )
            if requested_version is not None:
                candidates = [
                    chunk
                    for chunk in candidates
                    if chunk.version_number == int(requested_version)
                ]
            elif candidates:
                legacy_version = min(chunk.version_number for chunk in candidates)
                candidates = [
                    chunk for chunk in candidates
                    if chunk.version_number == legacy_version
                ]
            document_ids = {chunk.document_id for chunk in candidates}
            if not candidates:
                raise ValueError(
                    f"case {position} references a missing source: {key[0]} chunk {key[1]}"
                )
            if len(document_ids) != 1:
                raise ValueError(
                    f"case {position} source is ambiguous: {key[0]} chunk {key[1]}"
                )
            relevant_ids.add(candidates[0].id)
        cases.append(
            RetrievalCase(
                question=raw_case["question"],
                relevant_chunk_ids=frozenset(relevant_ids),
                category=raw_case.get("category", "fact"),
                answerable=raw_case.get("answerable", True),
            )
        )
    return cases


def relevant_document_ids(
    cases: list[RetrievalCase],
    repository: SqlAlchemyChunkRepository,
) -> frozenset[int]:
    relevant_chunk_ids = {
        chunk_id
        for case in cases
        for chunk_id in case.relevant_chunk_ids
    }
    chunk_documents = {
        chunk.id: chunk.document_id
        for chunk in repository.list_all()
        if chunk.id in relevant_chunk_ids
    }
    return frozenset(chunk_documents.values())


def main() -> None:
    args = parse_args()
    repository = SqlAlchemyChunkRepository(
        engine,
        include_historical_documents=True,
    )
    all_cases = load_cases(args.dataset, repository)
    cases = select_split(
        all_cases,
        args.split,
        calibration_fraction=args.calibration_fraction,
        seed=args.split_seed,
    )
    evaluation_document_ids = relevant_document_ids(cases, repository)
    tuning = tuning_for_profile(args.profile)
    reranker_candidate_budget = (
        settings.reranker_max_candidates if args.profile == "optimized" else 15
    )
    if args.validate_only:
        print(json.dumps({
            "dataset": str(args.dataset),
            "split": args.split,
            "case_count": len(cases),
            "answerable_case_count": sum(case.answerable for case in cases),
            "no_answer_case_count": sum(not case.answerable for case in cases),
            "categories": dict(sorted(Counter(case.category for case in cases).items())),
            "status": "valid",
        }, ensure_ascii=False, indent=2))
        return
    modes = ("keyword", "hybrid", "reranked") if args.mode == "compare" else (args.mode,)
    report = {
        "_meta": {
            "split": args.split,
            "split_seed": args.split_seed,
            "calibration_fraction": args.calibration_fraction,
            "case_count": len(cases),
            "answerability_guard_enabled": (
                settings.answerability_guard_enabled
                and not args.disable_answerability_guard
            ),
            "profile": args.profile,
            "retrieval_tuning": asdict(tuning),
            "reranker_candidate_budget": reranker_candidate_budget,
            "evidence_sufficiency_enabled": settings.evidence_sufficiency_enabled,
        }
    }

    for mode in modes:
        knowledge_base = create_knowledge_base(
            engine,
            retrieval_mode="keyword" if mode == "keyword" else "hybrid",
            chroma_path=settings.chroma_path,
            embedding_model=settings.embedding_model,
            reranker_mode=settings.reranker_mode if mode == "reranked" else "off",
            reranker_model=settings.reranker_model,
            reranker_backend=settings.reranker_backend,
            reranker_max_candidates=reranker_candidate_budget,
            reranker_cache_size=settings.reranker_cache_size,
            answerability_guard_enabled=(
                settings.answerability_guard_enabled
                and not args.disable_answerability_guard
            ),
            answerability_keyword_threshold=settings.answerability_keyword_threshold,
            answerability_vector_threshold=settings.answerability_vector_threshold,
            answerability_reranker_threshold=settings.answerability_reranker_threshold,
            answerability_reranked_signal=settings.answerability_reranked_signal,
            evidence_sufficiency_enabled=settings.evidence_sufficiency_enabled,
            include_historical_documents=True,
            document_ids_provider=lambda ids=evaluation_document_ids: ids,
            tuning=tuning,
        )
        if mode in {"hybrid", "reranked"} and not args.skip_reindex:
            document_ids = sorted({chunk.document_id for chunk in repository.list_all()})
            for document_id in document_ids:
                knowledge_base.index_document(document_id)
        metrics = asdict(evaluate_retrieval(knowledge_base, cases, k=args.k))
        if args.summary_only:
            case_results = metrics.pop("cases", [])
            metrics["missed_answerable_questions"] = [
                item["question"]
                for item in case_results
                if item["answerable"] and not item["hit"]
            ]
            metrics["failed_abstention_questions"] = [
                item["question"]
                for item in case_results
                if not item["answerable"] and not item["abstained"]
            ]
        report[mode] = metrics

    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
