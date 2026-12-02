from dataclasses import dataclass

from app.rag.models import SearchResult
from app.rag.evidence_sufficiency import EvidenceSufficiencyChecker


@dataclass(frozen=True)
class AnswerabilityDecision:
    accepted: bool
    signal: str
    score: float | None
    threshold: float | None
    reason: str
    evidence_sufficiency_score: float | None = None
    evidence_requirement: str | None = None


class AnswerabilityGuard:
    """Reject retrieval results whose strongest relevance signal is too weak."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        keyword_threshold: float = 0.0,
        vector_threshold: float = -1.0,
        reranker_threshold: float = float("-inf"),
        reranked_signal: str = "reranker",
        evidence_sufficiency_checker: EvidenceSufficiencyChecker | None = None,
    ) -> None:
        if reranked_signal not in {"vector", "reranker"}:
            raise ValueError("reranked_signal must be 'vector' or 'reranker'")
        self._enabled = enabled
        self._thresholds = {
            "keyword": keyword_threshold,
            "vector": vector_threshold,
            "reranker": reranker_threshold,
        }
        self._reranked_signal = reranked_signal
        self._evidence_sufficiency_checker = evidence_sufficiency_checker

    def decide(
        self,
        results: list[SearchResult],
        mode: str,
        *,
        question: str = "",
        evidence_results: list[SearchResult] | None = None,
    ) -> AnswerabilityDecision:
        signal, threshold_name = self._signal_for_mode(mode)
        score = self.score(results, signal)
        threshold = self._thresholds[threshold_name] if self._enabled else None
        relevance_accepted = bool(results) and (
            threshold is None or (score is not None and score >= threshold)
        )
        sufficiency = (
            self._evidence_sufficiency_checker.check(
                question,
                evidence_results if evidence_results is not None else results,
            )
            if self._evidence_sufficiency_checker is not None and results
            else None
        )
        sufficiency_accepted = sufficiency is None or sufficiency.sufficient
        accepted = relevance_accepted and (
            sufficiency_accepted if self._enabled else True
        )
        if not results:
            reason = "no_results"
        elif not self._enabled:
            reason = "guard_disabled"
        elif not relevance_accepted:
            reason = "relevance_below_threshold"
        elif not sufficiency_accepted:
            reason = sufficiency.reason
        else:
            reason = "accepted"
        return AnswerabilityDecision(
            accepted=accepted,
            signal=signal,
            score=score,
            threshold=threshold,
            reason=reason,
            evidence_sufficiency_score=(sufficiency.score if sufficiency else None),
            evidence_requirement=(sufficiency.requirement if sufficiency else None),
        )

    @staticmethod
    def score(results: list[SearchResult], signal: str) -> float | None:
        if not results:
            return None
        attributes = {
            "keyword": "keyword_score",
            "vector": "vector_score",
            "reranker": "reranker_score",
        }
        values = [
            float(value)
            for result in results
            if (value := getattr(result, attributes[signal])) is not None
        ]
        return max(values) if values else None

    def _signal_for_mode(self, mode: str) -> tuple[str, str]:
        if mode == "keyword" or mode == "keyword_fallback":
            return "keyword", "keyword"
        if mode == "hybrid_rrf_reranked":
            return self._reranked_signal, "reranker"
        return "vector", "vector"
