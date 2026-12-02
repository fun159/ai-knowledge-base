import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "")
    deepseek_api_key: str = os.getenv("DEEPSEEK_API_KEY", "")
    deepseek_base_url: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    deepseek_model: str = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
    auth_required: bool = os.getenv("AUTH_REQUIRED", "false").lower() in {
        "1", "true", "yes", "on"
    }
    bootstrap_admin_api_key: str = os.getenv("BOOTSTRAP_ADMIN_API_KEY", "")
    retrieval_mode: str = os.getenv("RAG_RETRIEVAL_MODE", "hybrid").lower()
    chroma_path: str = os.getenv("CHROMA_PATH", "./data/chroma")
    embedding_model: str = os.getenv(
        "EMBEDDING_MODEL",
        "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    )
    reranker_mode: str = os.getenv("RERANKER_MODE", "cross_encoder").lower()
    reranker_model: str = os.getenv(
        "RERANKER_MODEL",
        "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
    )
    reranker_backend: str = os.getenv("RERANKER_BACKEND", "torch").lower()
    reranker_max_candidates: int = int(os.getenv("RERANKER_MAX_CANDIDATES", "15"))
    reranker_cache_size: int = int(os.getenv("RERANKER_CACHE_SIZE", "2048"))
    rag_candidate_multiplier: int = int(os.getenv("RAG_CANDIDATE_MULTIPLIER", "4"))
    keyword_idf_enabled: bool = os.getenv(
        "KEYWORD_IDF_ENABLED", "true"
    ).lower() in {"1", "true", "yes", "on"}
    query_expansion_enabled: bool = os.getenv(
        "QUERY_EXPANSION_ENABLED", "true"
    ).lower() in {"1", "true", "yes", "on"}
    neighbor_expansion_radius: int = int(os.getenv("NEIGHBOR_EXPANSION_RADIUS", "1"))
    neighbor_score_decay: float = float(os.getenv("NEIGHBOR_SCORE_DECAY", "0.72"))
    answerability_guard_enabled: bool = os.getenv(
        "ANSWERABILITY_GUARD_ENABLED", "true"
    ).lower() in {"1", "true", "yes", "on"}
    answerability_keyword_threshold: float = float(
        os.getenv("ANSWERABILITY_KEYWORD_THRESHOLD", "0.0")
    )
    answerability_vector_threshold: float = float(
        os.getenv("ANSWERABILITY_VECTOR_THRESHOLD", "0.48349717259407043")
    )
    answerability_reranker_threshold: float = float(
        os.getenv("ANSWERABILITY_RERANKER_THRESHOLD", "-1.6499609351158142")
    )
    answerability_reranked_signal: str = os.getenv(
        "ANSWERABILITY_RERANKED_SIGNAL", "reranker"
    ).lower()
    evidence_sufficiency_enabled: bool = os.getenv(
        "EVIDENCE_SUFFICIENCY_ENABLED", "true"
    ).lower() in {"1", "true", "yes", "on"}
    max_upload_bytes: int = int(os.getenv("MAX_UPLOAD_BYTES", str(20 * 1024 * 1024)))
    max_batch_files: int = int(os.getenv("MAX_BATCH_FILES", "10"))
    max_batch_bytes: int = int(os.getenv("MAX_BATCH_BYTES", str(100 * 1024 * 1024)))
    max_document_pages: int = int(os.getenv("MAX_DOCUMENT_PAGES", "200"))
    ingestion_spool_path: str = os.getenv(
        "INGESTION_SPOOL_PATH", "./data/ingestion-spool"
    )
    ingestion_max_attempts: int = int(os.getenv("INGESTION_MAX_ATTEMPTS", "3"))
    ingestion_retry_delay_seconds: float = float(
        os.getenv("INGESTION_RETRY_DELAY_SECONDS", "5")
    )
    ingestion_poll_interval_seconds: float = float(
        os.getenv("INGESTION_POLL_INTERVAL_SECONDS", "1")
    )
    docling_formula_enrichment: bool = os.getenv(
        "DOCLING_FORMULA_ENRICHMENT", "true"
    ).lower() in {"1", "true", "yes", "on"}
    docling_formula_model: str = os.getenv(
        "DOCLING_FORMULA_MODEL", "codeformulav2"
    )


settings = Settings()
