import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from shutil import rmtree
from threading import Event, Lock, Thread
from uuid import uuid4

from sqlalchemy import Engine, text

from app.document_versions import DocumentVersionError, DocumentVersionStore
from app.rag.chunking import StructureAwareChunker
from app.rag.knowledge_base import KnowledgeBase
from app.rag.parsing import DocumentParser, DocumentParsingError


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PendingUpload:
    filename: str
    content_type: str
    content: bytes
    knowledge_base_id: int = 1
    supersedes_document_id: int | None = None
    version_label: str | None = None


class DocumentIngestionService:
    """Durable ingestion queue and complete document-processing workflow."""

    def __init__(
        self,
        engine: Engine,
        document_parser: DocumentParser,
        knowledge_base: KnowledgeBase,
        chunker: StructureAwareChunker,
        document_versions: DocumentVersionStore,
        *,
        vector_index_enabled: bool,
        spool_path: str = "./data/ingestion-spool",
        max_attempts: int = 3,
        retry_delay_seconds: float = 5,
        poll_interval_seconds: float = 1,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be positive")
        if retry_delay_seconds < 0 or poll_interval_seconds <= 0:
            raise ValueError("queue timing values must be non-negative")
        self._engine = engine
        self._document_parser = document_parser
        self._knowledge_base = knowledge_base
        self._chunker = chunker
        self._document_versions = document_versions
        self._vector_index_enabled = vector_index_enabled
        self._spool_root = Path(spool_path).resolve()
        self._max_attempts = max_attempts
        self._retry_delay_seconds = retry_delay_seconds
        self._poll_interval_seconds = poll_interval_seconds
        self._ingest_lock = Lock()
        self._lifecycle_lock = Lock()
        self._wake_event = Event()
        self._stop_event = Event()
        self._worker_thread: Thread | None = None

    def start(self) -> None:
        """Recover interrupted work and start the single-process queue worker."""
        with self._lifecycle_lock:
            if self._worker_thread and self._worker_thread.is_alive():
                return
            self._spool_root.mkdir(parents=True, exist_ok=True)
            self.recover_interrupted_jobs()
            self._stop_event.clear()
            self._worker_thread = Thread(
                target=self._worker_loop,
                name="document-ingestion-worker",
                daemon=True,
            )
            self._worker_thread.start()

    def stop(self, timeout: float = 10) -> None:
        with self._lifecycle_lock:
            worker = self._worker_thread
            if worker is None:
                return
            self._stop_event.set()
            self._wake_event.set()
        worker.join(timeout=timeout)
        with self._lifecycle_lock:
            if not worker.is_alive():
                self._worker_thread = None

    @property
    def worker_running(self) -> bool:
        worker = self._worker_thread
        return bool(worker and worker.is_alive())

    def job_counts(self) -> dict[str, int]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                text("SELECT status, COUNT(*) FROM ingestion_jobs GROUP BY status")
            ).all()
        return {status: count for status, count in rows}

    def ingest_immediately(self, upload: PendingUpload) -> dict:
        with self._ingest_lock:
            return self._ingest_one(upload)

    def submit(self, uploads: list[PendingUpload]) -> str:
        return self.create_job(uploads)

    def create_job(self, uploads: list[PendingUpload]) -> str:
        if not uploads:
            raise ValueError("at least one upload is required")
        knowledge_base_ids = {upload.knowledge_base_id for upload in uploads}
        if len(knowledge_base_ids) != 1:
            raise ValueError("a job cannot span multiple knowledge bases")

        job_id = str(uuid4())
        self._spool_root.mkdir(parents=True, exist_ok=True)
        job_directory = self._job_directory(job_id)
        job_directory.mkdir(parents=False, exist_ok=False)
        persisted: list[tuple[int, PendingUpload, str]] = []
        try:
            for ordinal, upload in enumerate(uploads, start=1):
                payload_path = job_directory / f"{ordinal:04d}.payload"
                temporary_path = job_directory / f"{ordinal:04d}.tmp"
                with temporary_path.open("xb") as payload_file:
                    payload_file.write(upload.content)
                    payload_file.flush()
                temporary_path.replace(payload_path)
                relative_path = payload_path.relative_to(self._spool_root).as_posix()
                persisted.append((ordinal, upload, relative_path))

            with self._engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        INSERT INTO ingestion_jobs (
                            id, knowledge_base_id, status, total_files,
                            completed_files, failed_files
                        )
                        VALUES (:id, :knowledge_base_id, 'queued', :total_files, 0, 0)
                        """
                    ),
                    {
                        "id": job_id,
                        "knowledge_base_id": uploads[0].knowledge_base_id,
                        "total_files": len(uploads),
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO ingestion_job_items (
                            job_id, ordinal, filename, content_type, payload_path,
                            supersedes_document_id, version_label,
                            status, stage, attempt_count, max_attempts
                        ) VALUES (
                            :job_id, :ordinal, :filename, :content_type, :payload_path,
                            :supersedes_document_id, :version_label,
                            'queued', 'queued', 0, :max_attempts
                        )
                        """
                    ),
                    [
                        {
                            "job_id": job_id,
                            "ordinal": ordinal,
                            "filename": upload.filename,
                            "content_type": upload.content_type
                            or "application/octet-stream",
                            "payload_path": payload_path,
                            "supersedes_document_id": upload.supersedes_document_id,
                            "version_label": upload.version_label,
                            "max_attempts": self._max_attempts,
                        }
                        for ordinal, upload, payload_path in persisted
                    ],
                )
        except Exception:
            self._remove_job_directory(job_directory)
            raise

        self._wake_event.set()
        return job_id

    def process_job(
        self,
        job_id: str,
        uploads: list[PendingUpload] | None = None,
    ) -> None:
        """Synchronously process one persisted job; useful for tests and one-shot tools."""
        del uploads
        if self._claim_job(job_id):
            self._process_claimed_job(job_id)

    def run_once(self) -> bool:
        """Claim and process one runnable job, returning whether work was found."""
        job_id = self._claim_next_job()
        if job_id is None:
            return False
        self._process_claimed_job(job_id)
        return True

    def retry_failed(self, job_id: str, knowledge_base_id: int) -> dict:
        with self._engine.begin() as connection:
            job_exists = connection.execute(
                text(
                    """
                    SELECT 1 FROM ingestion_jobs
                    WHERE id = :job_id AND knowledge_base_id = :knowledge_base_id
                    """
                ),
                {"job_id": job_id, "knowledge_base_id": knowledge_base_id},
            ).scalar_one_or_none()
            if job_exists is None:
                raise ValueError("没有找到该上传任务。")
            result = connection.execute(
                text(
                    """
                    UPDATE ingestion_job_items
                    SET status = 'queued', stage = 'queued', attempt_count = 0,
                        next_attempt_at = NULL, error_message = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE job_id = :job_id AND status = 'failed'
                      AND payload_path IS NOT NULL
                    """
                ),
                {"job_id": job_id},
            )
            if result.rowcount == 0:
                raise ValueError("该任务没有可重试的失败文件。")
            connection.execute(
                text(
                    """
                    UPDATE ingestion_jobs
                    SET status = 'queued', failed_files = 0,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = :job_id
                    """
                ),
                {"job_id": job_id},
            )
        self._refresh_job_counts(job_id)
        self._wake_event.set()
        return self.get_job(job_id, knowledge_base_id) or {}

    def recover_interrupted_jobs(self) -> int:
        """Return interrupted items to the queue without duplicating stored documents."""
        with self._engine.begin() as connection:
            items = connection.execute(
                text(
                    """
                    UPDATE ingestion_job_items
                    SET status = 'queued', stage = 'queued',
                        next_attempt_at = NULL,
                        error_message = '服务重启后已自动恢复任务。',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE status = 'processing'
                    """
                )
            )
            connection.execute(
                text(
                    """
                    UPDATE ingestion_jobs
                    SET status = 'queued', updated_at = CURRENT_TIMESTAMP
                    WHERE status = 'processing'
                    """
                )
            )
        if items.rowcount:
            self._wake_event.set()
        return int(items.rowcount or 0)

    def get_job(
        self,
        job_id: str,
        knowledge_base_id: int | None = None,
    ) -> dict | None:
        with self._engine.connect() as connection:
            job = connection.execute(
                text(
                    """
                    SELECT id, knowledge_base_id, status, total_files,
                           completed_files, failed_files,
                           created_at, updated_at
                    FROM ingestion_jobs
                    WHERE id = :job_id
                      AND (:knowledge_base_id IS NULL OR knowledge_base_id = :knowledge_base_id)
                    """
                ),
                {"job_id": job_id, "knowledge_base_id": knowledge_base_id},
            ).mappings().first()
            if job is None:
                return None
            items = connection.execute(
                text(
                    """
                    SELECT ordinal, filename, status, stage, document_id, parser,
                           chunk_count, index_status, error_message,
                           attempt_count, max_attempts, next_attempt_at,
                           created_at, updated_at
                    FROM ingestion_job_items
                    WHERE job_id = :job_id
                    ORDER BY ordinal
                    """
                ),
                {"job_id": job_id},
            ).mappings().all()
        result = dict(job)
        result["items"] = [dict(item) for item in items]
        return result

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                found_work = self.run_once()
            except Exception:
                logger.exception("persistent ingestion worker failed")
                found_work = False
            if not found_work:
                self._wake_event.wait(self._poll_interval_seconds)
                self._wake_event.clear()

    def _claim_next_job(self) -> str | None:
        with self._engine.begin() as connection:
            candidate = connection.execute(
                text(
                    """
                    SELECT j.id, j.status
                    FROM ingestion_jobs j
                    WHERE j.status IN ('queued', 'retrying')
                      AND EXISTS (
                          SELECT 1 FROM ingestion_job_items i
                          WHERE i.job_id = j.id
                            AND i.status IN ('queued', 'retrying')
                            AND (i.next_attempt_at IS NULL
                                 OR i.next_attempt_at <= CURRENT_TIMESTAMP)
                      )
                    ORDER BY j.created_at, j.id
                    LIMIT 1
                    """
                )
            ).mappings().first()
            if candidate is None:
                return None
            result = connection.execute(
                text(
                    """
                    UPDATE ingestion_jobs
                    SET status = 'processing', updated_at = CURRENT_TIMESTAMP
                    WHERE id = :job_id AND status = :expected_status
                    """
                ),
                {
                    "job_id": candidate["id"],
                    "expected_status": candidate["status"],
                },
            )
        return str(candidate["id"]) if result.rowcount == 1 else None

    def _claim_job(self, job_id: str) -> bool:
        with self._engine.begin() as connection:
            result = connection.execute(
                text(
                    """
                    UPDATE ingestion_jobs
                    SET status = 'processing', updated_at = CURRENT_TIMESTAMP
                    WHERE id = :job_id AND status IN ('queued', 'retrying')
                    """
                ),
                {"job_id": job_id},
            )
        return result.rowcount == 1

    def _process_claimed_job(self, job_id: str) -> None:
        while True:
            item = self._claim_next_item(job_id)
            if item is None:
                break
            self._process_item(item)
            self._refresh_job_counts(job_id)
        self._finalize_job(job_id)

    def _claim_next_item(self, job_id: str) -> dict | None:
        with self._engine.begin() as connection:
            candidate = connection.execute(
                text(
                    """
                    SELECT id, status
                    FROM ingestion_job_items
                    WHERE job_id = :job_id
                      AND status IN ('queued', 'retrying')
                      AND (next_attempt_at IS NULL
                           OR next_attempt_at <= CURRENT_TIMESTAMP)
                    ORDER BY ordinal
                    LIMIT 1
                    """
                ),
                {"job_id": job_id},
            ).mappings().first()
            if candidate is None:
                return None
            claimed = connection.execute(
                text(
                    """
                    UPDATE ingestion_job_items
                    SET status = 'processing', stage = 'parsing',
                        attempt_count = attempt_count + 1,
                        next_attempt_at = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = :item_id AND status = :expected_status
                    """
                ),
                {
                    "item_id": candidate["id"],
                    "expected_status": candidate["status"],
                },
            )
            if claimed.rowcount != 1:
                return None
            return dict(
                connection.execute(
                    text(
                        """
                        SELECT id, job_id, ordinal, filename, content_type,
                               payload_path, supersedes_document_id, version_label,
                               document_id, attempt_count, max_attempts
                        FROM ingestion_job_items WHERE id = :item_id
                        """
                    ),
                    {"item_id": candidate["id"]},
                ).mappings().one()
            )

    def _process_item(self, item: dict) -> None:
        try:
            with self._ingest_lock:
                if item["document_id"] is not None:
                    result = self._resume_stored_document(
                        int(item["document_id"]),
                        stage_callback=lambda stage: self._update_item(
                            item["job_id"], item["ordinal"], stage=stage
                        ),
                    )
                else:
                    content = self._read_payload(str(item["payload_path"] or ""))
                    result = self._ingest_one(
                        PendingUpload(
                            filename=str(item["filename"]),
                            content_type=str(item["content_type"]),
                            content=content,
                            knowledge_base_id=self._job_knowledge_base(item["job_id"]),
                            supersedes_document_id=item["supersedes_document_id"],
                            version_label=item["version_label"],
                        ),
                        stage_callback=lambda stage: self._update_item(
                            item["job_id"], item["ordinal"], stage=stage
                        ),
                        job_item_id=int(item["id"]),
                    )
        except Exception as error:
            attempt_count = int(item["attempt_count"])
            max_attempts = int(item["max_attempts"])
            if self._is_retryable(error) and attempt_count < max_attempts:
                delay = self._retry_delay_seconds * (2 ** (attempt_count - 1))
                next_attempt_at = (
                    None if delay == 0 else self._utcnow() + timedelta(seconds=delay)
                )
                self._update_item(
                    item["job_id"],
                    item["ordinal"],
                    status="retrying",
                    stage="retry_wait",
                    next_attempt_at=next_attempt_at,
                    error_message=(
                        f"第 {attempt_count}/{max_attempts} 次处理失败，"
                        f"系统将自动重试：{self._safe_error(error)}"
                    ),
                )
            else:
                self._update_item(
                    item["job_id"],
                    item["ordinal"],
                    status="failed",
                    stage="failed",
                    next_attempt_at=None,
                    error_message=self._safe_error(error),
                )
            return

        self._update_item(
            item["job_id"],
            item["ordinal"],
            status="completed",
            stage="completed",
            document_id=result["document_id"],
            parser=result["parser"],
            chunk_count=result["chunk_count"],
            index_status=result["index_status"],
            error_message=result["warning"],
            next_attempt_at=None,
        )
        self._delete_payload(item["payload_path"])
        self._update_item(item["job_id"], item["ordinal"], payload_path=None)

    def _ingest_one(
        self,
        upload: PendingUpload,
        stage_callback=None,
        job_item_id: int | None = None,
    ) -> dict:
        parsed = self._document_parser.parse(upload.filename, upload.content)
        chunks = self._chunker.chunk(parsed.text)
        if not chunks:
            raise DocumentParsingError("文档分块后没有可索引的文本内容。")
        if stage_callback:
            stage_callback("storing")

        with self._engine.begin() as connection:
            version = self._document_versions.prepare_insert(
                connection,
                supersedes_document_id=upload.supersedes_document_id,
                version_label=upload.version_label,
                knowledge_base_id=upload.knowledge_base_id,
            )
            result = connection.execute(
                text(
                    """
                    INSERT INTO documents (
                        knowledge_base_id,
                        document_group_id, version_number, is_current,
                        supersedes_document_id, version_label,
                        filename, file_type, parser, file_size_bytes,
                        unresolved_formula_count, content
                    )
                    VALUES (
                        :knowledge_base_id,
                        :document_group_id, :version_number, :is_current,
                        :supersedes_document_id, :version_label,
                        :filename, :file_type, :parser, :file_size_bytes,
                        :unresolved_formula_count, :content
                    )
                    """
                ),
                {
                    **asdict(version),
                    "filename": parsed.filename,
                    "file_type": upload.content_type or "application/octet-stream",
                    "parser": parsed.parser,
                    "file_size_bytes": len(upload.content),
                    "unresolved_formula_count": parsed.unresolved_formula_count,
                    "content": parsed.text,
                },
            )
            document_id = int(result.lastrowid)
            connection.execute(
                text(
                    """
                    INSERT INTO document_chunks (
                        document_id, chunk_index, page_number, heading_path, content
                    )
                    VALUES (
                        :document_id, :chunk_index, :page_number, :heading_path, :content
                    )
                    """
                ),
                [
                    {
                        "document_id": document_id,
                        "chunk_index": index,
                        "page_number": chunk.page_number,
                        "heading_path": chunk.heading_path,
                        "content": chunk.content,
                    }
                    for index, chunk in enumerate(chunks)
                ],
            )
            if job_item_id is not None:
                connection.execute(
                    text(
                        """
                        UPDATE ingestion_job_items
                        SET document_id = :document_id, parser = :parser,
                            chunk_count = :chunk_count,
                            stage = :stage, updated_at = CURRENT_TIMESTAMP
                        WHERE id = :job_item_id
                        """
                    ),
                    {
                        "document_id": document_id,
                        "parser": parsed.parser,
                        "chunk_count": len(chunks),
                        "stage": "indexing" if self._vector_index_enabled else "storing",
                        "job_item_id": job_item_id,
                    },
                )

        index_status, warnings = self._index_document(
            document_id,
            parsed.unresolved_formula_count,
            stage_callback,
        )
        return {
            "message": "文档上传并处理成功",
            "document_id": document_id,
            "document_group_id": version.document_group_id,
            "version_number": version.version_number,
            "is_current": version.is_current,
            "supersedes_document_id": version.supersedes_document_id,
            "version_label": version.version_label,
            "filename": parsed.filename,
            "parser": parsed.parser,
            "chunk_count": len(chunks),
            "index_status": index_status,
            "unresolved_formula_count": parsed.unresolved_formula_count,
            "formula_status": (
                "ready" if parsed.unresolved_formula_count == 0 else "incomplete"
            ),
            "warning": " ".join(warnings) or None,
        }

    def _resume_stored_document(self, document_id: int, stage_callback=None) -> dict:
        with self._engine.connect() as connection:
            document = connection.execute(
                text(
                    """
                    SELECT id, parser, unresolved_formula_count
                    FROM documents WHERE id = :document_id
                    """
                ),
                {"document_id": document_id},
            ).mappings().first()
            if document is None:
                raise DocumentVersionError("已入库文档不存在，无法恢复任务。")
            chunk_count = int(
                connection.execute(
                    text(
                        "SELECT COUNT(*) FROM document_chunks WHERE document_id = :document_id"
                    ),
                    {"document_id": document_id},
                ).scalar_one()
            )
        index_status, warnings = self._index_document(
            document_id,
            int(document["unresolved_formula_count"] or 0),
            stage_callback,
        )
        return {
            "document_id": document_id,
            "parser": str(document["parser"]),
            "chunk_count": chunk_count,
            "index_status": index_status,
            "warning": " ".join(warnings) or None,
        }

    def _index_document(
        self,
        document_id: int,
        unresolved_formula_count: int,
        stage_callback=None,
    ) -> tuple[str, list[str]]:
        index_status = "disabled"
        warnings: list[str] = []
        if unresolved_formula_count:
            warnings.append(
                f"仍有 {unresolved_formula_count} 处数学公式未解码，请检查公式识别模型。"
            )
        if self._vector_index_enabled:
            if stage_callback:
                stage_callback("indexing")
            try:
                self._knowledge_base.index_document(document_id)
                index_status = "ready"
            except Exception as error:
                index_status = "failed"
                warnings.append(f"文档已保存，但向量索引失败：{type(error).__name__}")
        return index_status, warnings

    def _job_knowledge_base(self, job_id: str) -> int:
        with self._engine.connect() as connection:
            return int(
                connection.execute(
                    text("SELECT knowledge_base_id FROM ingestion_jobs WHERE id = :job_id"),
                    {"job_id": job_id},
                ).scalar_one()
            )

    def _update_item(self, job_id: str, ordinal: int, **fields) -> None:
        allowed_fields = {
            "status",
            "stage",
            "document_id",
            "parser",
            "chunk_count",
            "index_status",
            "error_message",
            "next_attempt_at",
            "payload_path",
        }
        assignments = [f"{name} = :{name}" for name in fields if name in allowed_fields]
        if not assignments:
            return
        assignments.append("updated_at = CURRENT_TIMESTAMP")
        parameters = {
            name: value for name, value in fields.items() if name in allowed_fields
        }
        parameters.update({"job_id": job_id, "ordinal": ordinal})
        with self._engine.begin() as connection:
            connection.execute(
                text(
                    f"""
                    UPDATE ingestion_job_items
                    SET {', '.join(assignments)}
                    WHERE job_id = :job_id AND ordinal = :ordinal
                    """
                ),
                parameters,
            )

    def _refresh_job_counts(self, job_id: str) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE ingestion_jobs
                    SET completed_files = (
                            SELECT COUNT(*) FROM ingestion_job_items
                            WHERE job_id = :job_id AND status = 'completed'
                        ),
                        failed_files = (
                            SELECT COUNT(*) FROM ingestion_job_items
                            WHERE job_id = :job_id AND status = 'failed'
                        ),
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = :job_id
                    """
                ),
                {"job_id": job_id},
            )

    def _finalize_job(self, job_id: str) -> None:
        with self._engine.begin() as connection:
            counts = connection.execute(
                text(
                    """
                    SELECT
                        SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
                        SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed,
                        SUM(CASE WHEN status IN ('queued', 'processing', 'retrying')
                                 THEN 1 ELSE 0 END) AS pending,
                        SUM(CASE WHEN status = 'retrying' THEN 1 ELSE 0 END) AS retrying
                    FROM ingestion_job_items WHERE job_id = :job_id
                    """
                ),
                {"job_id": job_id},
            ).mappings().one()
            completed = int(counts["completed"] or 0)
            failed = int(counts["failed"] or 0)
            pending = int(counts["pending"] or 0)
            retrying = int(counts["retrying"] or 0)
            if pending:
                status = "retrying" if retrying else "queued"
            elif failed == 0:
                status = "completed"
            elif completed == 0:
                status = "failed"
            else:
                status = "partial_failed"
            connection.execute(
                text(
                    """
                    UPDATE ingestion_jobs
                    SET status = :status, completed_files = :completed,
                        failed_files = :failed, updated_at = CURRENT_TIMESTAMP
                    WHERE id = :job_id
                    """
                ),
                {
                    "job_id": job_id,
                    "status": status,
                    "completed": completed,
                    "failed": failed,
                },
            )

    def _job_directory(self, job_id: str) -> Path:
        candidate = (self._spool_root / job_id).resolve()
        if candidate.parent != self._spool_root:
            raise ValueError("invalid ingestion job path")
        return candidate

    def _resolve_payload(self, relative_path: str) -> Path:
        if not relative_path:
            raise FileNotFoundError("上传文件载荷不存在。")
        candidate = (self._spool_root / relative_path).resolve()
        if not candidate.is_relative_to(self._spool_root):
            raise ValueError("invalid ingestion payload path")
        return candidate

    def _read_payload(self, relative_path: str) -> bytes:
        return self._resolve_payload(relative_path).read_bytes()

    def _delete_payload(self, relative_path: str | None) -> None:
        if not relative_path:
            return
        path = self._resolve_payload(relative_path)
        path.unlink(missing_ok=True)
        try:
            path.parent.rmdir()
        except OSError:
            pass

    def _remove_job_directory(self, directory: Path) -> None:
        resolved = directory.resolve()
        if resolved.parent != self._spool_root:
            raise ValueError("refusing to remove an unsafe ingestion path")
        if resolved.exists():
            rmtree(resolved)

    @staticmethod
    def _is_retryable(error: Exception) -> bool:
        return not isinstance(
            error,
            (DocumentParsingError, DocumentVersionError, FileNotFoundError, ValueError),
        )

    @staticmethod
    def _safe_error(error: Exception) -> str:
        if isinstance(error, (DocumentParsingError, DocumentVersionError)):
            message = str(error).strip()
            return message[:1000] if message else "文档解析失败"
        if isinstance(error, FileNotFoundError):
            return "持久化上传文件不存在，无法继续处理。"
        return f"处理失败：{type(error).__name__}"

    @staticmethod
    def _utcnow() -> datetime:
        return datetime.now(timezone.utc).replace(tzinfo=None)
