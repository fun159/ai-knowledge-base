from dataclasses import dataclass, replace


@dataclass(frozen=True)
class CalibrationObservation:
    answerable: bool
    score: float | None


@dataclass(frozen=True)
class ThresholdMetrics:
    threshold: float
    answerable_recall: float
    no_answer_accuracy: float
    balanced_accuracy: float
    accepted_answerable: int
    rejected_unanswerable: int
    constraint_satisfied: bool = True


def calibrate_threshold(
    observations: list[CalibrationObservation],
    *,
    min_answerable_recall: float = 0.9,
) -> ThresholdMetrics:
    if not observations:
        raise ValueError("at least one observation is required")
    if not 0 <= min_answerable_recall <= 1:
        raise ValueError("min_answerable_recall must be between 0 and 1")
    finite_scores = sorted({item.score for item in observations if item.score is not None})
    if not finite_scores:
        return _measure(observations, 0.0)
    thresholds = [finite_scores[0] - 1e-6]
    thresholds.extend(
        (lower + upper) / 2
        for lower, upper in zip(finite_scores, finite_scores[1:], strict=False)
    )
    thresholds.append(finite_scores[-1] + 1e-6)
    measured = [_measure(observations, threshold) for threshold in thresholds]
    eligible = [item for item in measured if item.answerable_recall >= min_answerable_recall]
    candidates = eligible or measured
    best = max(
        candidates,
        key=lambda item: (
            item.balanced_accuracy,
            item.no_answer_accuracy,
            item.answerable_recall,
            item.threshold,
        ),
    )
    return best if eligible else replace(best, constraint_satisfied=False)


def _measure(
    observations: list[CalibrationObservation],
    threshold: float,
) -> ThresholdMetrics:
    answerable = [item for item in observations if item.answerable]
    unanswerable = [item for item in observations if not item.answerable]
    accepted_answerable = sum(
        item.score is not None and item.score >= threshold for item in answerable
    )
    rejected_unanswerable = sum(
        item.score is None or item.score < threshold for item in unanswerable
    )
    answerable_recall = accepted_answerable / len(answerable) if answerable else 0.0
    no_answer_accuracy = rejected_unanswerable / len(unanswerable) if unanswerable else 0.0
    return ThresholdMetrics(
        threshold=threshold,
        answerable_recall=answerable_recall,
        no_answer_accuracy=no_answer_accuracy,
        balanced_accuracy=(answerable_recall + no_answer_accuracy) / 2,
        accepted_answerable=accepted_answerable,
        rejected_unanswerable=rejected_unanswerable,
    )
