from collections import defaultdict
from dataclasses import dataclass
from hashlib import blake2b

from app.rag.evaluation import RetrievalCase


@dataclass(frozen=True)
class EvaluationSplit:
    calibration: tuple[RetrievalCase, ...]
    test: tuple[RetrievalCase, ...]


def stratified_split(
    cases: list[RetrievalCase],
    *,
    calibration_fraction: float = 0.7,
    seed: str = "20261027",
) -> EvaluationSplit:
    if not 0 < calibration_fraction < 1:
        raise ValueError("calibration_fraction must be between 0 and 1")
    groups: dict[tuple[str, bool], list[RetrievalCase]] = defaultdict(list)
    for case in cases:
        groups[(case.category, case.answerable)].append(case)

    calibration: list[RetrievalCase] = []
    test: list[RetrievalCase] = []
    for key in sorted(groups):
        ordered = sorted(
            groups[key],
            key=lambda case: _stable_key(case.question, seed),
        )
        if len(ordered) == 1:
            calibration_count = 1
        else:
            calibration_count = max(
                1,
                min(len(ordered) - 1, int(len(ordered) * calibration_fraction)),
            )
        calibration.extend(ordered[:calibration_count])
        test.extend(ordered[calibration_count:])

    return EvaluationSplit(
        calibration=tuple(sorted(calibration, key=lambda case: case.question)),
        test=tuple(sorted(test, key=lambda case: case.question)),
    )


def select_split(
    cases: list[RetrievalCase],
    split_name: str,
    *,
    calibration_fraction: float = 0.7,
    seed: str = "20261027",
) -> list[RetrievalCase]:
    if split_name == "all":
        return cases
    split = stratified_split(
        cases,
        calibration_fraction=calibration_fraction,
        seed=seed,
    )
    if split_name == "calibration":
        return list(split.calibration)
    if split_name == "test":
        return list(split.test)
    raise ValueError("split_name must be 'all', 'calibration', or 'test'")


def _stable_key(question: str, seed: str) -> str:
    return blake2b(f"{seed}\0{question}".encode("utf-8"), digest_size=16).hexdigest()
