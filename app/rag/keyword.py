from math import log

from app.rag.models import KnowledgeChunk, SearchResult
from app.rag.query_expansion import QueryExpander
from app.rag.text import query_terms


def score_chunk(
    question: str,
    terms: set[str],
    content: str,
    *,
    term_weights: dict[str, float] | None = None,
) -> float:
    normalized_content = content.lower()
    score = 30.0 if question.lower().strip() in normalized_content else 0.0
    for term in terms:
        occurrences = normalized_content.count(term)
        if occurrences:
            weight = term_weights.get(term, 1.0) if term_weights else 1.0
            score += min(occurrences, 3) * (8 if len(term) >= 3 else 4) * weight
    return score


class KeywordRanker:
    def __init__(
        self,
        *,
        idf_enabled: bool = False,
        query_expansion_enabled: bool = False,
        query_expander: QueryExpander | None = None,
    ) -> None:
        self._idf_enabled = idf_enabled
        self._query_expansion_enabled = query_expansion_enabled
        self._query_expander = query_expander or QueryExpander()

    def rank(
        self,
        question: str,
        chunks: list[KnowledgeChunk],
        limit: int,
    ) -> list[SearchResult]:
        scoring_question = (
            self._query_expander.expand(question)
            if self._query_expansion_enabled
            else question
        )
        terms = query_terms(scoring_question)
        if not terms:
            return []

        term_weights = self._term_weights(terms, chunks)

        scored = []
        for chunk in chunks:
            searchable_content = "\n".join(
                part for part in (chunk.heading_path, chunk.content) if part
            )
            score = score_chunk(
                question,
                terms,
                searchable_content,
                term_weights=term_weights,
            )
            scored.append(SearchResult(chunk=chunk, score=score, keyword_score=score))
        matched = [result for result in scored if result.score > 0]
        matched.sort(
            key=lambda result: (
                -result.score,
                result.chunk.filename,
                result.chunk.chunk_index,
            )
        )
        return matched[:limit]

    def _term_weights(
        self,
        terms: set[str],
        chunks: list[KnowledgeChunk],
    ) -> dict[str, float]:
        if not self._idf_enabled or not chunks:
            return {}
        normalized_chunks = [
            "\n".join(part for part in (chunk.heading_path, chunk.content) if part).lower()
            for chunk in chunks
        ]
        corpus_size = len(normalized_chunks)
        return {
            term: 1.0
            + log(
                (corpus_size + 1)
                / (1 + sum(term in content for content in normalized_chunks))
            )
            for term in terms
        }
