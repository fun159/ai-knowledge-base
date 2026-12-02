import logging
from contextlib import asynccontextmanager
from dataclasses import asdict
from time import perf_counter
from typing import Literal

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    UploadFile,
)
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from openai import OpenAI
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.access_control import (
    AccessControl,
    AuthenticationError,
    AuthorizationError,
    KnowledgeBaseAccess,
    Principal,
)
from app.chat_history import ChatHistoryStore
from app.config import settings
from app.database import engine
from app.document_versions import DocumentVersionError, DocumentVersionStore
from app.evaluation_store import EvaluationCaseStore
from app.generation_evaluation import GenerationEvaluationStore
from app.ingestion import DocumentIngestionService, PendingUpload
from app.rag.adapters.docling_converter import DoclingMarkdownConverter
from app.rag.chunking import StructureAwareChunker
from app.rag.citations import CitationContext
from app.rag.evaluation import evaluate_retrieval
from app.rag.generation import GroundedAnswerGenerator
from app.rag.parsing import DocumentParser, DocumentParsingError
from app.rag.runtime import create_knowledge_base
from app.rag.retrieval_tuning import RetrievalTuning
from app.ui import apply_ui_cache_headers, build_ui_redirect


logger = logging.getLogger(__name__)


@asynccontextmanager
async def application_lifespan(_app: FastAPI):
    access_control.bootstrap_admin(settings.bootstrap_admin_api_key or None)
    ingestion_service.start()
    try:
        yield
    finally:
        ingestion_service.stop()


app = FastAPI(title="智答库 API", lifespan=application_lifespan)
access_control = AccessControl(engine, auth_required=settings.auth_required)


@app.middleware("http")
async def disable_ui_cache(request, call_next):
    response = await call_next(request)
    return apply_ui_cache_headers(request.url.path, response)

app.mount(
    "/ui",
    StaticFiles(directory="static", html=True),
    name="static",
)

deepseek_client = OpenAI(
    api_key=settings.deepseek_api_key,
    base_url=settings.deepseek_base_url,
)
answer_generator = GroundedAnswerGenerator(
    deepseek_client,
    model=settings.deepseek_model,
)
retrieval_tuning = RetrievalTuning(
    candidate_multiplier=settings.rag_candidate_multiplier,
    keyword_idf_enabled=settings.keyword_idf_enabled,
    query_expansion_enabled=settings.query_expansion_enabled,
    neighbor_expansion_radius=settings.neighbor_expansion_radius,
    neighbor_score_decay=settings.neighbor_score_decay,
)

retrieval_knowledge_base = create_knowledge_base(
    engine,
    retrieval_mode=settings.retrieval_mode,
    chroma_path=settings.chroma_path,
    embedding_model=settings.embedding_model,
    reranker_mode=settings.reranker_mode,
    reranker_model=settings.reranker_model,
    reranker_backend=settings.reranker_backend,
    reranker_max_candidates=settings.reranker_max_candidates,
    reranker_cache_size=settings.reranker_cache_size,
    answerability_guard_enabled=settings.answerability_guard_enabled,
    answerability_keyword_threshold=settings.answerability_keyword_threshold,
    answerability_vector_threshold=settings.answerability_vector_threshold,
    answerability_reranker_threshold=settings.answerability_reranker_threshold,
    answerability_reranked_signal=settings.answerability_reranked_signal,
    evidence_sufficiency_enabled=settings.evidence_sufficiency_enabled,
    tuning=retrieval_tuning,
)
document_parser = DocumentParser(
    DoclingMarkdownConverter(
        formula_enrichment=settings.docling_formula_enrichment,
        formula_model_preset=settings.docling_formula_model,
    ),
    max_file_size=settings.max_upload_bytes,
    max_pages=settings.max_document_pages,
)
document_chunker = StructureAwareChunker()
document_version_store = DocumentVersionStore(engine)
ingestion_service = DocumentIngestionService(
    engine,
    document_parser,
    retrieval_knowledge_base,
    document_chunker,
    document_version_store,
    vector_index_enabled=settings.retrieval_mode == "hybrid",
    spool_path=settings.ingestion_spool_path,
    max_attempts=settings.ingestion_max_attempts,
    retry_delay_seconds=settings.ingestion_retry_delay_seconds,
    poll_interval_seconds=settings.ingestion_poll_interval_seconds,
)
evaluation_case_store = EvaluationCaseStore(engine)
chat_history_store = ChatHistoryStore(engine)
generation_evaluation_store = GenerationEvaluationStore(engine)
keyword_knowledge_base = create_knowledge_base(
    engine,
    retrieval_mode="keyword",
    chroma_path=settings.chroma_path,
    embedding_model=settings.embedding_model,
    answerability_guard_enabled=settings.answerability_guard_enabled,
    answerability_keyword_threshold=settings.answerability_keyword_threshold,
    answerability_vector_threshold=settings.answerability_vector_threshold,
    answerability_reranker_threshold=settings.answerability_reranker_threshold,
    answerability_reranked_signal=settings.answerability_reranked_signal,
    evidence_sufficiency_enabled=settings.evidence_sufficiency_enabled,
    document_ids_provider=evaluation_case_store.source_document_ids,
    tuning=retrieval_tuning,
)
baseline_hybrid_knowledge_base = create_knowledge_base(
    engine,
    retrieval_mode="hybrid",
    chroma_path=settings.chroma_path,
    embedding_model=settings.embedding_model,
    reranker_mode="off",
    answerability_guard_enabled=settings.answerability_guard_enabled,
    answerability_keyword_threshold=settings.answerability_keyword_threshold,
    answerability_vector_threshold=settings.answerability_vector_threshold,
    answerability_reranker_threshold=settings.answerability_reranker_threshold,
    answerability_reranked_signal=settings.answerability_reranked_signal,
    evidence_sufficiency_enabled=settings.evidence_sufficiency_enabled,
    document_ids_provider=evaluation_case_store.source_document_ids,
    tuning=retrieval_tuning,
)
evaluation_hybrid_knowledge_base = create_knowledge_base(
    engine,
    retrieval_mode="hybrid",
    chroma_path=settings.chroma_path,
    embedding_model=settings.embedding_model,
    reranker_mode=settings.reranker_mode,
    reranker_model=settings.reranker_model,
    reranker_backend=settings.reranker_backend,
    reranker_max_candidates=settings.reranker_max_candidates,
    reranker_cache_size=settings.reranker_cache_size,
    answerability_guard_enabled=settings.answerability_guard_enabled,
    answerability_keyword_threshold=settings.answerability_keyword_threshold,
    answerability_vector_threshold=settings.answerability_vector_threshold,
    answerability_reranker_threshold=settings.answerability_reranker_threshold,
    answerability_reranked_signal=settings.answerability_reranked_signal,
    evidence_sufficiency_enabled=settings.evidence_sufficiency_enabled,
    document_ids_provider=evaluation_case_store.source_document_ids,
    tuning=retrieval_tuning,
)


class EvaluationCaseCreate(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    chunk_ids: list[int] = Field(default_factory=list, max_length=20)
    category: Literal["fact", "method", "multi_hop", "summary", "unanswerable"] = "fact"
    answerable: bool = True


class AnswerEvaluationUpsert(BaseModel):
    faithfulness_score: int = Field(ge=1, le=5)
    completeness_score: int = Field(ge=1, le=5)
    citation_correct: bool
    hallucination: bool
    notes: str = Field(default="", max_length=2000)


class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)


class UserCreate(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    display_name: str = Field(min_length=1, max_length=100)
    platform_role: Literal["admin", "member"] = "member"


class MembershipUpsert(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    membership_role: Literal["owner", "editor", "viewer"]


def current_principal(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> Principal:
    try:
        return access_control.authenticate(x_api_key)
    except AuthenticationError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error


def current_knowledge_base(
    x_knowledge_base_id: int | None = Header(
        default=None,
        alias="X-Knowledge-Base-ID",
    ),
    principal: Principal = Depends(current_principal),
) -> KnowledgeBaseAccess:
    knowledge_base_id = x_knowledge_base_id
    if knowledge_base_id is None:
        available = access_control.list_knowledge_bases(principal)
        if not available:
            raise HTTPException(status_code=403, detail="当前用户没有可访问的知识库。")
        knowledge_base_id = int(available[0]["id"])
    try:
        return access_control.require(principal, knowledge_base_id, "read")
    except AuthorizationError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error


def require_capability(
    principal: Principal,
    knowledge_base_id: int,
    capability: str,
) -> None:
    try:
        access_control.require(principal, knowledge_base_id, capability)
    except AuthorizationError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error


def require_document(knowledge_base_id: int, document_id: int) -> None:
    with engine.connect() as connection:
        exists = connection.execute(
            text(
                """
                SELECT 1 FROM documents
                WHERE id = :document_id AND knowledge_base_id = :knowledge_base_id
                """
            ),
            {
                "document_id": document_id,
                "knowledge_base_id": knowledge_base_id,
            },
        ).scalar_one_or_none()
    if exists is None:
        raise HTTPException(status_code=404, detail="没有找到该知识库中的文档。")


@app.get("/", include_in_schema=False)
async def root():
    return build_ui_redirect()


@app.get("/auth/me")
def auth_me(principal: Principal = Depends(current_principal)):
    return {
        "id": principal.id,
        "username": principal.username,
        "display_name": principal.display_name,
        "platform_role": principal.platform_role,
        "auth_required": settings.auth_required,
    }


@app.get("/knowledge-bases")
def list_knowledge_bases(principal: Principal = Depends(current_principal)):
    knowledge_bases = access_control.list_knowledge_bases(principal)
    return {"knowledge_bases": knowledge_bases, "total": len(knowledge_bases)}


@app.post("/knowledge-bases", status_code=201)
def create_knowledge_base_route(
    payload: KnowledgeBaseCreate,
    principal: Principal = Depends(current_principal),
):
    try:
        return access_control.create_knowledge_base(
            principal,
            name=payload.name,
            description=payload.description,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.post("/users", status_code=201)
def create_user_route(
    payload: UserCreate,
    principal: Principal = Depends(current_principal),
):
    try:
        return access_control.create_user(
            principal,
            username=payload.username,
            display_name=payload.display_name,
            platform_role=payload.platform_role,
        )
    except AuthorizationError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.put("/knowledge-bases/{knowledge_base_id}/members")
def upsert_knowledge_base_member(
    knowledge_base_id: int,
    payload: MembershipUpsert,
    principal: Principal = Depends(current_principal),
):
    try:
        return access_control.add_member(
            principal,
            knowledge_base_id,
            username=payload.username,
            membership_role=payload.membership_role,
        )
    except AuthorizationError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get("/knowledge-bases/{knowledge_base_id}/members")
def list_knowledge_base_members(
    knowledge_base_id: int,
    principal: Principal = Depends(current_principal),
):
    try:
        members = access_control.list_members(principal, knowledge_base_id)
    except AuthorizationError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    return {"members": members, "total": len(members)}


@app.get("/live")
def liveness_check():
    return {"status": "ok"}


@app.get("/ready", responses={503: {"description": "Application is not ready"}})
def readiness_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT payload_path, next_attempt_at FROM ingestion_job_items WHERE 1 = 0"))
    except SQLAlchemyError:
        return JSONResponse({"status": "unavailable", "reason": "database_or_schema"}, status_code=503)
    if not ingestion_service.worker_running:
        return JSONResponse({"status": "unavailable", "reason": "ingestion_worker"}, status_code=503)
    return {"status": "ready"}


@app.get("/ops/ingestion")
def ingestion_operations(principal: Principal = Depends(current_principal)):
    if principal.platform_role != "admin":
        raise HTTPException(status_code=403, detail="仅平台管理员可查看队列统计。")
    try:
        return {
            "worker_running": ingestion_service.worker_running,
            "jobs_by_status": ingestion_service.job_counts(),
        }
    except SQLAlchemyError:
        logger.exception("Could not read ingestion queue counts")
        raise HTTPException(status_code=503, detail="暂时无法读取队列统计。") from None


@app.get("/health", responses={503: {"description": "Database is unavailable"}})
def health_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {
            "status": "ok",
            "database": "connected",
            "retrieval_mode": settings.retrieval_mode,
            "reranker_mode": settings.reranker_mode,
            "reranker_backend": settings.reranker_backend,
            "reranker_max_candidates": settings.reranker_max_candidates,
            "reranker_cache_size": settings.reranker_cache_size,
            "candidate_multiplier": settings.rag_candidate_multiplier,
            "keyword_idf_enabled": settings.keyword_idf_enabled,
            "query_expansion_enabled": settings.query_expansion_enabled,
            "neighbor_expansion_radius": settings.neighbor_expansion_radius,
            "answerability_guard_enabled": settings.answerability_guard_enabled,
            "answerability_keyword_threshold": settings.answerability_keyword_threshold,
            "answerability_vector_threshold": settings.answerability_vector_threshold,
            "answerability_reranker_threshold": settings.answerability_reranker_threshold,
            "answerability_reranked_signal": settings.answerability_reranked_signal,
            "evidence_sufficiency_enabled": settings.evidence_sufficiency_enabled,
            "docling_formula_enrichment": settings.docling_formula_enrichment,
            "docling_formula_model": settings.docling_formula_model,
            "ingestion_queue": "durable_local_spool",
            "ingestion_worker_running": ingestion_service.worker_running,
        }
    except SQLAlchemyError as error:
        return JSONResponse({
            "status": "error",
            "database": "unavailable",
            "error_type": type(error).__name__,
            "retrieval_mode": settings.retrieval_mode,
            "reranker_mode": settings.reranker_mode,
            "reranker_backend": settings.reranker_backend,
            "reranker_max_candidates": settings.reranker_max_candidates,
            "reranker_cache_size": settings.reranker_cache_size,
            "candidate_multiplier": settings.rag_candidate_multiplier,
            "keyword_idf_enabled": settings.keyword_idf_enabled,
            "query_expansion_enabled": settings.query_expansion_enabled,
            "neighbor_expansion_radius": settings.neighbor_expansion_radius,
            "answerability_guard_enabled": settings.answerability_guard_enabled,
            "evidence_sufficiency_enabled": settings.evidence_sufficiency_enabled,
            "docling_formula_enrichment": settings.docling_formula_enrichment,
        }, status_code=503)


@app.post("/documents/upload")
async def upload_document(
    file: UploadFile = File(...),
    principal: Principal = Depends(current_principal),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_capability(principal, knowledge_base.id, "write")
    if not file.filename:
        raise HTTPException(status_code=400, detail="上传文件缺少文件名。")
    try:
        file_content = await file.read(settings.max_upload_bytes + 1)
        result = ingestion_service.ingest_immediately(
            PendingUpload(
                filename=file.filename,
                content_type=file.content_type or "application/octet-stream",
                content=file_content,
                knowledge_base_id=knowledge_base.id,
            )
        )
    except DocumentParsingError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return result


@app.post("/documents/upload-batch", status_code=202)
async def upload_document_batch(
    files: list[UploadFile] = File(...),
    principal: Principal = Depends(current_principal),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_capability(principal, knowledge_base.id, "write")
    if not files:
        raise HTTPException(status_code=400, detail="请至少选择一份文件。")
    if len(files) > settings.max_batch_files:
        raise HTTPException(
            status_code=400,
            detail=f"每批最多上传 {settings.max_batch_files} 份文件。",
        )

    uploads: list[PendingUpload] = []
    total_bytes = 0
    for file in files:
        if not file.filename:
            raise HTTPException(status_code=400, detail="上传文件缺少文件名。")
        content = await file.read(settings.max_upload_bytes + 1)
        if len(content) > settings.max_upload_bytes:
            max_mb = settings.max_upload_bytes / (1024 * 1024)
            raise HTTPException(status_code=400, detail=f"{file.filename} 超过 {max_mb:g} MB 上传限制。")
        total_bytes += len(content)
        if total_bytes > settings.max_batch_bytes:
            max_mb = settings.max_batch_bytes / (1024 * 1024)
            raise HTTPException(status_code=400, detail=f"本批文件总大小超过 {max_mb:g} MB。")
        uploads.append(
            PendingUpload(
                filename=file.filename,
                content_type=file.content_type or "application/octet-stream",
                content=content,
                knowledge_base_id=knowledge_base.id,
            )
        )

    job_id = ingestion_service.submit(uploads)
    return {"job_id": job_id, "status": "queued", "total_files": len(uploads)}


@app.post("/documents/{document_id}/versions", status_code=202)
async def upload_document_version(
    document_id: int,
    file: UploadFile = File(...),
    version_label: str | None = Form(default=None),
    principal: Principal = Depends(current_principal),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_capability(principal, knowledge_base.id, "write")
    require_document(knowledge_base.id, document_id)
    if not file.filename:
        raise HTTPException(status_code=400, detail="上传文件缺少文件名。")
    content = await file.read(settings.max_upload_bytes + 1)
    if len(content) > settings.max_upload_bytes:
        max_mb = settings.max_upload_bytes / (1024 * 1024)
        raise HTTPException(status_code=400, detail=f"{file.filename} 超过 {max_mb:g} MB 上传限制。")
    upload = PendingUpload(
        filename=file.filename,
        content_type=file.content_type or "application/octet-stream",
        content=content,
        knowledge_base_id=knowledge_base.id,
        supersedes_document_id=document_id,
        version_label=version_label,
    )
    job_id = ingestion_service.submit([upload])
    return {"job_id": job_id, "status": "queued", "total_files": 1}


@app.get("/ingestion-jobs/{job_id}")
def get_ingestion_job(
    job_id: str,
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    job = ingestion_service.get_job(job_id, knowledge_base.id)
    if job is None:
        raise HTTPException(status_code=404, detail="没有找到该上传任务。")
    return job


@app.post("/ingestion-jobs/{job_id}/retry", status_code=202)
def retry_ingestion_job(
    job_id: str,
    principal: Principal = Depends(current_principal),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_capability(principal, knowledge_base.id, "write")
    try:
        return ingestion_service.retry_failed(job_id, knowledge_base.id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get("/documents")
def list_documents(
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    documents = document_version_store.list_documents(knowledge_base.id)
    return {"documents": documents, "total": len(documents)}


@app.put("/documents/{document_id}/current")
def set_current_document_version(
    document_id: int,
    principal: Principal = Depends(current_principal),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_capability(principal, knowledge_base.id, "write")
    try:
        document = document_version_store.set_current(document_id, knowledge_base.id)
    except DocumentVersionError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return {"message": "已切换当前版本，后续问答只检索该版本。", **document}


@app.get("/documents/{document_id}/chunks")
def list_document_chunks(
    document_id: int,
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_document(knowledge_base.id, document_id)
    chunks = retrieval_knowledge_base.list_document_chunks(document_id)
    if not chunks:
        raise HTTPException(status_code=404, detail="没有找到该文档或文档分块。")
    return {
        "document_id": document_id,
        "chunks": [
            {
                "id": chunk.id,
                "chunk_index": chunk.chunk_index + 1,
                "content": chunk.content,
                "heading_path": chunk.heading_path,
                "page_number": chunk.page_number,
            }
            for chunk in chunks
        ],
    }


@app.get("/search")
def search_documents(
    keyword: str = Query(min_length=2, max_length=500),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    response = retrieval_knowledge_base.search(
        keyword,
        limit=8,
        knowledge_base_id=knowledge_base.id,
    )
    return {
        "query": keyword,
        "retrieval_mode": response.mode,
        "warning": response.warning,
        "diagnostics": response.diagnostics,
        "results": [
            {
                "filename": result.chunk.filename,
                "chunk_index": result.chunk.chunk_index + 1,
                "content": result.chunk.content,
                "heading_path": result.chunk.heading_path,
                "page_number": result.chunk.page_number,
                "score": round(result.score, 6),
                "keyword_rank": result.keyword_rank,
                "vector_rank": result.vector_rank,
                "reranker_score": result.reranker_score,
                "keyword_score": result.keyword_score,
                "vector_score": result.vector_score,
            }
            for result in response.results
        ],
    }


@app.post("/documents/{document_id}/index")
def index_document(
    document_id: int,
    principal: Principal = Depends(current_principal),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_capability(principal, knowledge_base.id, "write")
    require_document(knowledge_base.id, document_id)
    if settings.retrieval_mode != "hybrid":
        raise HTTPException(status_code=409, detail="当前未启用混合检索。")
    try:
        indexed_count = retrieval_knowledge_base.index_document(document_id)
    except Exception as error:
        raise HTTPException(status_code=503, detail="向量索引创建失败，请检查模型和索引配置。") from error
    if indexed_count == 0:
        raise HTTPException(status_code=404, detail="没有找到可索引的文档分块。")
    return {"document_id": document_id, "indexed_chunk_count": indexed_count, "status": "ready"}


@app.get("/ask")
def ask_question(
    question: str = Query(min_length=2, max_length=500),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    total_started = perf_counter()
    retrieval_started = perf_counter()
    retrieval = retrieval_knowledge_base.search(
        question,
        knowledge_base_id=knowledge_base.id,
    )
    retrieval_latency_ms = round((perf_counter() - retrieval_started) * 1000, 3)
    if not retrieval.results:
        guard_rejected = bool(retrieval.diagnostics.get("answerability_rejected"))
        answerability_reason = retrieval.diagnostics.get("answerability_reason")
        if answerability_reason in {"missing_answer_shape", "explicit_absence"}:
            answer = "找到了相关内容，但现有文档没有提供问题所要求的具体答案。"
        elif guard_rejected:
            answer = "知识库中的证据相关性不足，无法可靠回答这个问题。"
        else:
            answer = "没有在已上传的文档中找到与该问题相关的内容。请换一种说法，或上传包含答案的文档。"
        total_latency_ms = round((perf_counter() - total_started) * 1000, 3)
        chat_history_store.append(
            knowledge_base_id=knowledge_base.id,
            question=question,
            answer=answer,
            citations=[],
            citation_status="abstained",
            abstained=True,
            retrieval_mode=retrieval.mode,
            retrieval_latency_ms=retrieval_latency_ms,
            generation_latency_ms=0,
            total_latency_ms=total_latency_ms,
            prompt_tokens=0,
            completion_tokens=0,
        )
        return {
            "answer": answer,
            "sources": [],
            "citations": [],
            "evidence": [],
            "citation_status": "abstained",
            "retrieval_mode": retrieval.mode,
            "retrieval_warning": retrieval.warning,
            "abstained": True,
            "telemetry": {
                "retrieval_latency_ms": retrieval_latency_ms,
                "generation_latency_ms": 0,
                "total_latency_ms": total_latency_ms,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "retry_count": 0,
            },
            "answerability": {
                "signal": retrieval.diagnostics.get("answerability_signal"),
                "score": retrieval.diagnostics.get("answerability_score"),
                "threshold": retrieval.diagnostics.get("answerability_threshold"),
                "reason": retrieval.diagnostics.get("answerability_reason"),
                "evidence_requirement": retrieval.diagnostics.get("evidence_requirement"),
                "evidence_sufficiency_score": retrieval.diagnostics.get("evidence_sufficiency_score"),
            },
        }

    citation_context = CitationContext.from_results(retrieval.results, limit=3)

    try:
        generation = answer_generator.generate(question, citation_context)
    except Exception as error:
        raise HTTPException(status_code=502, detail="AI 服务暂时不可用，请稍后再试。") from error

    validation = generation.validation
    cited_references = set(validation.references)
    evidence = [
        item.as_response(cited=item.reference in cited_references)
        for item in citation_context.evidence
    ]
    citations = [item.as_response(cited=True) for item in validation.cited_evidence]
    sources = list(dict.fromkeys(item.filename for item in validation.cited_evidence))
    total_latency_ms = round((perf_counter() - total_started) * 1000, 3)
    chat_history_store.append(
        knowledge_base_id=knowledge_base.id,
        question=question,
        answer=validation.answer,
        citations=citations,
        citation_status=validation.status,
        abstained=validation.abstained,
        retrieval_mode=retrieval.mode,
        model_name=settings.deepseek_model,
        retrieval_latency_ms=retrieval_latency_ms,
        generation_latency_ms=generation.latency_ms,
        total_latency_ms=total_latency_ms,
        prompt_tokens=generation.prompt_tokens,
        completion_tokens=generation.completion_tokens,
        retry_count=generation.retry_count,
    )
    return {
        "answer": validation.answer,
        "sources": sources,
        "citations": citations,
        "evidence": evidence,
        "citation_status": validation.status,
        "retrieval_mode": retrieval.mode,
        "retrieval_warning": retrieval.warning,
        "abstained": validation.abstained,
        "telemetry": {
            "model": settings.deepseek_model,
            "retrieval_latency_ms": retrieval_latency_ms,
            "generation_latency_ms": generation.latency_ms,
            "total_latency_ms": total_latency_ms,
            "prompt_tokens": generation.prompt_tokens,
            "completion_tokens": generation.completion_tokens,
            "retry_count": generation.retry_count,
        },
        "answerability": {
            "signal": retrieval.diagnostics.get("answerability_signal"),
            "score": retrieval.diagnostics.get("answerability_score"),
            "threshold": retrieval.diagnostics.get("answerability_threshold"),
            "reason": retrieval.diagnostics.get("answerability_reason"),
            "evidence_requirement": retrieval.diagnostics.get("evidence_requirement"),
            "evidence_sufficiency_score": retrieval.diagnostics.get("evidence_sufficiency_score"),
        },
    }


@app.get("/history")
def get_chat_history(
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    return {
        "history": chat_history_store.list_recent(
            limit=20,
            knowledge_base_id=knowledge_base.id,
        )
    }


@app.get("/answer-evaluations")
def list_answer_evaluations(
    principal: Principal = Depends(current_principal),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_capability(principal, knowledge_base.id, "evaluate")
    evaluations = generation_evaluation_store.list_all(
        knowledge_base_id=knowledge_base.id
    )
    return {"evaluations": evaluations, "total": len(evaluations)}


@app.put("/answer-evaluations/{chat_id}")
def upsert_answer_evaluation(
    chat_id: int,
    payload: AnswerEvaluationUpsert,
    principal: Principal = Depends(current_principal),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_capability(principal, knowledge_base.id, "evaluate")
    try:
        return generation_evaluation_store.upsert(
            chat_id=chat_id,
            faithfulness_score=payload.faithfulness_score,
            completeness_score=payload.completeness_score,
            citation_correct=payload.citation_correct,
            hallucination=payload.hallucination,
            notes=payload.notes,
            knowledge_base_id=knowledge_base.id,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get("/evaluations/generation-summary")
def generation_evaluation_summary(
    principal: Principal = Depends(current_principal),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_capability(principal, knowledge_base.id, "evaluate")
    return generation_evaluation_store.summary(knowledge_base_id=knowledge_base.id)


@app.get("/evaluation-cases")
def list_evaluation_cases(
    principal: Principal = Depends(current_principal),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_capability(principal, knowledge_base.id, "evaluate")
    cases = evaluation_case_store.list_all(knowledge_base_id=knowledge_base.id)
    return {"cases": cases, "total": len(cases)}


@app.post("/evaluation-cases", status_code=201)
def create_evaluation_case(
    payload: EvaluationCaseCreate,
    principal: Principal = Depends(current_principal),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_capability(principal, knowledge_base.id, "evaluate")
    if payload.answerable and not payload.chunk_ids:
        raise HTTPException(status_code=400, detail="可回答问题必须选择至少一个正确文本块。")
    if not payload.answerable and payload.chunk_ids:
        raise HTTPException(status_code=400, detail="无答案问题不能绑定正确文本块。")
    try:
        return evaluation_case_store.create(
            payload.question,
            payload.chunk_ids,
            category=payload.category,
            answerable=payload.answerable,
            knowledge_base_id=knowledge_base.id,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.delete("/evaluation-cases/{case_id}")
def delete_evaluation_case(
    case_id: int,
    principal: Principal = Depends(current_principal),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_capability(principal, knowledge_base.id, "evaluate")
    if not evaluation_case_store.delete(
        case_id,
        knowledge_base_id=knowledge_base.id,
    ):
        raise HTTPException(status_code=404, detail="没有找到该评测问题。")
    return {"message": "评测问题已删除", "case_id": case_id}


@app.post("/evaluations/retrieval")
def run_retrieval_evaluation(
    k: int = Query(default=5, ge=1, le=20),
    principal: Principal = Depends(current_principal),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_capability(principal, knowledge_base.id, "evaluate")
    cases = evaluation_case_store.as_retrieval_cases(
        knowledge_base_id=knowledge_base.id
    )
    if not cases:
        raise HTTPException(status_code=400, detail="请先添加至少一个评测问题。")
    return {
        "k": k,
        "keyword": asdict(evaluate_retrieval(
            keyword_knowledge_base, cases, k=k, knowledge_base_id=knowledge_base.id
        )),
        "hybrid": asdict(evaluate_retrieval(
            baseline_hybrid_knowledge_base, cases, k=k, knowledge_base_id=knowledge_base.id
        )),
        "reranked": asdict(evaluate_retrieval(
            evaluation_hybrid_knowledge_base, cases, k=k, knowledge_base_id=knowledge_base.id
        )),
    }


@app.delete("/documents/{document_id}")
def delete_document(
    document_id: int,
    principal: Principal = Depends(current_principal),
    knowledge_base: KnowledgeBaseAccess = Depends(current_knowledge_base),
):
    require_capability(principal, knowledge_base.id, "write")
    with engine.begin() as connection:
        result = connection.execute(
            text(
                """
                DELETE FROM documents
                WHERE id = :document_id AND knowledge_base_id = :knowledge_base_id
                """
            ),
            {
                "document_id": document_id,
                "knowledge_base_id": knowledge_base.id,
            },
        )
    if result.rowcount == 0:
        return {"message": "文档不存在", "document_id": document_id}
    vector_warning = None
    try:
        retrieval_knowledge_base.remove_document(document_id)
    except Exception as error:
        vector_warning = f"数据库记录已删除，但向量索引清理失败：{type(error).__name__}"
    return {
        "message": "文档删除成功",
        "document_id": document_id,
        "warning": vector_warning,
    }
