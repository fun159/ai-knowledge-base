import argparse
import json
from dataclasses import asdict
from pathlib import Path

from app.config import settings
from app.database import engine
from app.rag.adapters.sqlalchemy_repository import SqlAlchemyChunkRepository
from app.rag.calibration import CalibrationObservation, calibrate_threshold
from app.rag.dataset_split import select_split
from app.rag.evaluation_dataset import read_evaluation_dataset, require_calibratable
from app.rag.runtime import create_knowledge_base
from tools.evaluate_retrieval import (
    load_cases,
    relevant_document_ids,
    tuning_for_profile,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Calibrate retrieval abstention thresholds.")
    parser.add_argument("dataset", type=Path)
    parser.add_argument(
        "--mode",
        choices=("keyword", "hybrid", "reranked", "compare"),
        default="compare",
    )
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--min-hit-preservation", type=float, default=1.0)
    parser.add_argument("--summary-only", action="store_true")
    parser.add_argument(
        "--split",
        choices=("all", "calibration", "test"),
        default="calibration",
    )
    parser.add_argument("--calibration-fraction", type=float, default=0.7)
    parser.add_argument("--split-seed", default="20261027")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    try:
        require_calibratable(read_evaluation_dataset(args.dataset))
    except ValueError as error:
        raise SystemExit(f"error: {error}") from error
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
    tuning = tuning_for_profile("optimized")
    modes = ("keyword", "hybrid", "reranked") if args.mode == "compare" else (args.mode,)
    report = {
        "_meta": {
            "split": args.split,
            "split_seed": args.split_seed,
            "calibration_fraction": args.calibration_fraction,
            "case_count": len(cases),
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
            reranker_max_candidates=settings.reranker_max_candidates,
            reranker_cache_size=settings.reranker_cache_size,
            answerability_guard_enabled=False,
            answerability_reranked_signal=settings.answerability_reranked_signal,
            evidence_sufficiency_enabled=settings.evidence_sufficiency_enabled,
            include_historical_documents=True,
            document_ids_provider=lambda ids=evaluation_document_ids: ids,
            tuning=tuning,
        )
        observations = []
        labelled_scores = []
        raw_hit_count = 0
        for case in cases:
            response = knowledge_base.search(case.question, limit=args.k)
            score = response.diagnostics.get("answerability_score")
            numeric_score = float(score) if score is not None else None
            retrieved_ids = {result.chunk.id for result in response.results}
            retrieval_hit = bool(case.relevant_chunk_ids.intersection(retrieved_ids))
            if not case.answerable or retrieval_hit:
                observations.append(CalibrationObservation(case.answerable, numeric_score))
            raw_hit_count += int(retrieval_hit)
            labelled_scores.append({
                "question": case.question,
                "answerable": case.answerable,
                "retrieval_hit": retrieval_hit,
                "score": numeric_score,
                "signal": response.diagnostics["answerability_signal"],
            })
        recommendation = calibrate_threshold(
            observations,
            min_answerable_recall=args.min_hit_preservation,
        )
        report[mode] = {
            "raw_hit_count": raw_hit_count,
            "calibration_positive_count": sum(item.answerable for item in observations),
            "recommendation": asdict(recommendation),
        }
        if not args.summary_only:
            report[mode]["scores"] = labelled_scores
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
