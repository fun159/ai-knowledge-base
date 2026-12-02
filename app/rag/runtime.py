from collections.abc import Callable, Collection

from sqlalchemy import Engine

from app.rag.answerability import AnswerabilityGuard
from app.rag.adapters.chroma_index import ChromaVectorIndex
from app.rag.adapters.cross_encoder_reranker import CrossEncoderReranker
from app.rag.adapters.sqlalchemy_repository import SqlAlchemyChunkRepository
from app.rag.knowledge_base import KnowledgeBase
from app.rag.evidence_sufficiency import EvidenceSufficiencyChecker
from app.rag.retrieval_tuning import RetrievalTuning


def create_knowledge_base(
    engine: Engine,
    *,
    retrieval_mode: str,
    chroma_path: str,
    embedding_model: str,
    reranker_mode: str = "off",
    reranker_model: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
    reranker_backend: str = "torch",
    reranker_max_candidates: int = 15,
    reranker_cache_size: int = 2048,
    answerability_guard_enabled: bool = False,
    answerability_keyword_threshold: float = 0.0,
    answerability_vector_threshold: float = -1.0,
    answerability_reranker_threshold: float = float("-inf"),
    answerability_reranked_signal: str = "reranker",
    include_historical_documents: bool = False,
    document_ids_provider: Callable[[], Collection[int]] | None = None,
    tuning: RetrievalTuning | None = None,
    evidence_sufficiency_enabled: bool = False,
) -> KnowledgeBase:
    repository = SqlAlchemyChunkRepository(
        engine,
        include_historical_documents=include_historical_documents,
        document_ids_provider=document_ids_provider,
    )
    vector_index = None
    reranker = None
    if retrieval_mode == "hybrid":
        vector_index = ChromaVectorIndex(
            persist_path=chroma_path,
            model_name=embedding_model,
        )
        if reranker_mode == "cross_encoder":
            reranker = CrossEncoderReranker(
                reranker_model,
                backend=reranker_backend,
                max_candidates=reranker_max_candidates,
                cache_size=reranker_cache_size,
            )
        elif reranker_mode != "off":
            raise ValueError("RERANKER_MODE must be 'off' or 'cross_encoder'")
    elif retrieval_mode != "keyword":
        raise ValueError("RAG_RETRIEVAL_MODE must be 'keyword' or 'hybrid'")
    answerability_guard = AnswerabilityGuard(
        enabled=answerability_guard_enabled,
        keyword_threshold=answerability_keyword_threshold,
        vector_threshold=answerability_vector_threshold,
        reranker_threshold=answerability_reranker_threshold,
        reranked_signal=answerability_reranked_signal,
        evidence_sufficiency_checker=(
            EvidenceSufficiencyChecker() if evidence_sufficiency_enabled else None
        ),
    )
    return KnowledgeBase(
        repository,
        vector_index,
        reranker,
        answerability_guard,
        tuning=tuning or RetrievalTuning(),
    )
