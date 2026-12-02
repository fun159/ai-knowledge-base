from dataclasses import dataclass
from math import ceil
from time import perf_counter

from app.rag.knowledge_base import KnowledgeBase


@dataclass(frozen=True)
class RetrievalCase:
    question: str
    relevant_chunk_ids: frozenset[int]
    category: str = "fact"
    answerable: bool = True


@dataclass(frozen=True)
class RetrievalMetrics:
    case_count: int
    answerable_case_count: int
    no_answer_case_count: int
    hit_rate: float
    recall: float
    mean_reciprocal_rank: float
    no_answer_accuracy: float | None
    average_latency_ms: float
    p95_latency_ms: float
    cases: tuple["RetrievalCaseResult", ...]


@dataclass(frozen=True)
class RetrievalCaseResult:
    question: str
    category: str
    answerable: bool
    hit: bool
    recall: float
    reciprocal_rank: float
    latency_ms: float
    retrieved_chunk_ids: tuple[int, ...]
    retrieval_mode: str
    warning: str | None
    diagnostics: dict[str, int | float | str]
    abstained: bool


def evaluate_retrieval(
    knowledge_base: KnowledgeBase,
    cases: list[RetrievalCase],
    *,
    k: int = 5,
    knowledge_base_id: int | None = None,
) -> RetrievalMetrics:
    if not cases:
        raise ValueError("at least one evaluation case is required")
    if k <= 0:
        raise ValueError("k must be positive")

    hit_total = 0
    recall_total = 0.0
    reciprocal_rank_total = 0.0
    answerable_count = 0
    no_answer_count = 0
    correct_abstentions = 0
    latencies: list[float] = []
    case_results: list[RetrievalCaseResult] = []

    for case in cases:
        if case.answerable and not case.relevant_chunk_ids:
            raise ValueError("each answerable case needs at least one relevant chunk")
        if not case.answerable and case.relevant_chunk_ids:
            raise ValueError("unanswerable cases cannot have relevant chunks")

        started_at = perf_counter()
        response = knowledge_base.search(
            case.question,
            limit=k,
            knowledge_base_id=knowledge_base_id,
        )
        latency_ms = (perf_counter() - started_at) * 1000
        latencies.append(latency_ms)
        retrieved_ids = [result.chunk.id for result in response.results]
        abstained = not retrieved_ids
        reciprocal_rank = 0.0
        if case.answerable:
            answerable_count += 1
            relevant_retrieved = case.relevant_chunk_ids.intersection(retrieved_ids)
            hit = bool(relevant_retrieved)
            if hit:
                hit_total += 1
            case_recall = len(relevant_retrieved) / len(case.relevant_chunk_ids)
            recall_total += case_recall
            for rank, chunk_id in enumerate(retrieved_ids, start=1):
                if chunk_id in case.relevant_chunk_ids:
                    reciprocal_rank = 1.0 / rank
                    reciprocal_rank_total += reciprocal_rank
                    break
        else:
            no_answer_count += 1
            hit = abstained
            case_recall = 1.0 if abstained else 0.0
            correct_abstentions += int(abstained)
        case_results.append(
            RetrievalCaseResult(
                question=case.question,
                category=case.category,
                answerable=case.answerable,
                hit=hit,
                recall=case_recall,
                reciprocal_rank=reciprocal_rank,
                latency_ms=round(latency_ms, 3),
                retrieved_chunk_ids=tuple(retrieved_ids),
                retrieval_mode=response.mode,
                warning=response.warning,
                diagnostics=response.diagnostics,
                abstained=abstained,
            )
        )

    count = len(cases)
    ordered_latencies = sorted(latencies)
    p95_index = max(0, ceil(0.95 * count) - 1)
    return RetrievalMetrics(
        case_count=count,
        answerable_case_count=answerable_count,
        no_answer_case_count=no_answer_count,
        hit_rate=hit_total / answerable_count if answerable_count else 0.0,
        recall=recall_total / answerable_count if answerable_count else 0.0,
        mean_reciprocal_rank=(
            reciprocal_rank_total / answerable_count if answerable_count else 0.0
        ),
        no_answer_accuracy=(
            correct_abstentions / no_answer_count if no_answer_count else None
        ),
        average_latency_ms=sum(latencies) / count,
        p95_latency_ms=ordered_latencies[p95_index],
        cases=tuple(case_results),
    )
