import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import create_engine, text

from app.document_versions import DocumentVersionStore
from app.ingestion import DocumentIngestionService, PendingUpload
from app.rag.chunking import StructureAwareChunker
from app.rag.parsing import DocumentParsingError, ParsedDocument


class FakeParser:
    def __init__(self) -> None:
        self.attempts: dict[str, int] = {}

    def parse(self, filename: str, content: bytes) -> ParsedDocument:
        self.attempts[filename] = self.attempts.get(filename, 0) + 1
        if filename == "broken.pdf":
            raise DocumentParsingError("测试解析失败")
        if filename == "transient.txt" and self.attempts[filename] == 1:
            raise RuntimeError("temporary parser outage")
        unresolved = 2 if filename == "formula.pdf" else 0
        return ParsedDocument(
            filename=filename,
            text=content.decode(),
            parser="fake",
            unresolved_formula_count=unresolved,
        )


class FakeKnowledgeBase:
    def __init__(self) -> None:
        self.indexed_document_ids: list[int] = []

    def index_document(self, document_id: int) -> int:
        self.indexed_document_ids.append(document_id)
        return 1


class DocumentIngestionServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.spool = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.spool.cleanup)
        self.engine = create_engine("sqlite://")
        with self.engine.begin() as connection:
            for statement in SCHEMA:
                connection.execute(text(statement))
        self.knowledge_base = FakeKnowledgeBase()
        self.parser = FakeParser()
        self.service = DocumentIngestionService(
            self.engine,
            self.parser,
            self.knowledge_base,
            StructureAwareChunker(),
            DocumentVersionStore(self.engine),
            vector_index_enabled=True,
            spool_path=self.spool.name,
            max_attempts=3,
            retry_delay_seconds=0,
        )

    def test_batch_continues_after_one_file_fails(self) -> None:
        uploads = [
            PendingUpload("good.txt", "text/plain", b"useful knowledge"),
            PendingUpload("broken.pdf", "application/pdf", b"not a pdf"),
            PendingUpload("second.md", "text/markdown", b"more knowledge"),
        ]

        job_id = self.service.create_job(uploads)
        queued = self.service.get_job(job_id)
        self.assertEqual(queued["status"], "queued")

        self.service.process_job(job_id, uploads)
        finished = self.service.get_job(job_id)

        self.assertEqual(finished["status"], "partial_failed")
        self.assertEqual(finished["completed_files"], 2)
        self.assertEqual(finished["failed_files"], 1)
        self.assertEqual([item["status"] for item in finished["items"]], [
            "completed",
            "failed",
            "completed",
        ])
        self.assertEqual(finished["items"][0]["stage"], "completed")
        self.assertEqual(finished["items"][1]["error_message"], "测试解析失败")
        self.assertEqual(len(self.knowledge_base.indexed_document_ids), 2)

    def test_job_payload_is_persisted_before_processing(self) -> None:
        job_id = self.service.submit(
            [PendingUpload("durable.txt", "text/plain", b"survives restart")]
        )

        with self.engine.connect() as connection:
            payload_path = connection.execute(
                text(
                    "SELECT payload_path FROM ingestion_job_items WHERE job_id = :job_id"
                ),
                {"job_id": job_id},
            ).scalar_one()

        self.assertEqual(
            (Path(self.spool.name) / payload_path).read_bytes(),
            b"survives restart",
        )

    def test_transient_failure_is_retried_automatically(self) -> None:
        job_id = self.service.submit(
            [PendingUpload("transient.txt", "text/plain", b"retry me")]
        )

        self.service.process_job(job_id)
        job = self.service.get_job(job_id)

        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["items"][0]["attempt_count"], 2)
        self.assertEqual(self.parser.attempts["transient.txt"], 2)

    def test_interrupted_job_is_recovered(self) -> None:
        job_id = self.service.submit(
            [PendingUpload("restart.txt", "text/plain", b"resume me")]
        )
        with self.engine.begin() as connection:
            connection.execute(
                text("UPDATE ingestion_jobs SET status = 'processing' WHERE id = :job_id"),
                {"job_id": job_id},
            )
            connection.execute(
                text(
                    """
                    UPDATE ingestion_job_items
                    SET status = 'processing', stage = 'parsing'
                    WHERE job_id = :job_id
                    """
                ),
                {"job_id": job_id},
            )

        recovered = self.service.recover_interrupted_jobs()
        self.service.process_job(job_id)

        self.assertEqual(recovered, 1)
        self.assertEqual(self.service.get_job(job_id)["status"], "completed")

    def test_manual_retry_requeues_failed_files(self) -> None:
        job_id = self.service.submit(
            [PendingUpload("broken.pdf", "application/pdf", b"bad")]
        )
        self.service.process_job(job_id)

        retried = self.service.retry_failed(job_id, 1)

        self.assertEqual(retried["status"], "queued")
        self.assertEqual(retried["items"][0]["status"], "queued")
        self.assertEqual(retried["items"][0]["attempt_count"], 0)

    def test_recovery_does_not_duplicate_an_already_stored_document(self) -> None:
        job_id = self.service.submit(
            [PendingUpload("stored.txt", "text/plain", b"already stored")]
        )
        with self.engine.begin() as connection:
            document_id = int(
                connection.execute(
                    text(
                        """
                        INSERT INTO documents (
                            knowledge_base_id, document_group_id, version_number,
                            is_current, filename, file_type, parser,
                            file_size_bytes, content
                        ) VALUES (
                            1, 'stored-group', 1, TRUE, 'stored.txt',
                            'text/plain', 'fake', 14, 'already stored'
                        )
                        """
                    )
                ).lastrowid
            )
            connection.execute(
                text(
                    """
                    INSERT INTO document_chunks (
                        document_id, chunk_index, content
                    ) VALUES (:document_id, 0, 'already stored')
                    """
                ),
                {"document_id": document_id},
            )
            connection.execute(
                text(
                    """
                    UPDATE ingestion_job_items
                    SET status = 'processing', stage = 'indexing',
                        document_id = :document_id
                    WHERE job_id = :job_id
                    """
                ),
                {"job_id": job_id, "document_id": document_id},
            )
            connection.execute(
                text("UPDATE ingestion_jobs SET status = 'processing' WHERE id = :job_id"),
                {"job_id": job_id},
            )

        self.service.recover_interrupted_jobs()
        self.service.process_job(job_id)

        with self.engine.connect() as connection:
            document_count = connection.execute(
                text("SELECT COUNT(*) FROM documents")
            ).scalar_one()
        self.assertEqual(document_count, 1)
        self.assertEqual(self.service.get_job(job_id)["status"], "completed")

    def test_ingestion_persists_and_warns_about_unresolved_formulas(self) -> None:
        result = self.service.ingest_immediately(
            PendingUpload("formula.pdf", "application/pdf", b"formula document")
        )

        with self.engine.connect() as connection:
            stored_count = connection.execute(
                text(
                    "SELECT unresolved_formula_count FROM documents WHERE id = :document_id"
                ),
                {"document_id": result["document_id"]},
            ).scalar_one()

        self.assertEqual(stored_count, 2)
        self.assertEqual(result["formula_status"], "incomplete")
        self.assertIn("2 处数学公式未解码", result["warning"])

    def test_ingestion_persists_page_numbers_from_pagebreak_markers(self) -> None:
        result = self.service.ingest_immediately(
            PendingUpload(
                "paged.pdf",
                "application/pdf",
                "第一页。\n\n<!-- pagebreak -->\n\n第二页。".encode(),
            )
        )

        with self.engine.connect() as connection:
            page_numbers = connection.execute(
                text(
                    "SELECT page_number FROM document_chunks "
                    "WHERE document_id = :document_id ORDER BY chunk_index"
                ),
                {"document_id": result["document_id"]},
            ).scalars().all()

        self.assertEqual(page_numbers, [1, 2])

    def test_new_version_supersedes_old_version_and_becomes_current(self) -> None:
        first = self.service.ingest_immediately(
            PendingUpload("guide-v1.txt", "text/plain", b"first version")
        )
        second = self.service.ingest_immediately(
            PendingUpload(
                "guide-v2.txt",
                "text/plain",
                b"second version",
                supersedes_document_id=first["document_id"],
                version_label="修订版",
            )
        )

        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT id, document_group_id, version_number, is_current,
                           supersedes_document_id, version_label
                    FROM documents
                    ORDER BY version_number
                    """
                )
            ).mappings().all()

        self.assertEqual(rows[0]["document_group_id"], rows[1]["document_group_id"])
        self.assertEqual([row["version_number"] for row in rows], [1, 2])
        self.assertEqual([bool(row["is_current"]) for row in rows], [False, True])
        self.assertEqual(rows[1]["supersedes_document_id"], first["document_id"])
        self.assertEqual(second["version_label"], "修订版")


SCHEMA = [
    """
    CREATE TABLE documents (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        knowledge_base_id INTEGER NOT NULL DEFAULT 1,
        document_group_id CHAR(36) NOT NULL,
        version_number INT NOT NULL DEFAULT 1,
        is_current BOOLEAN NOT NULL DEFAULT TRUE,
        supersedes_document_id BIGINT,
        version_label VARCHAR(100),
        filename VARCHAR(255) NOT NULL,
        file_type VARCHAR(100) NOT NULL,
        parser VARCHAR(32) NOT NULL,
        file_size_bytes BIGINT NOT NULL,
        unresolved_formula_count INT NOT NULL DEFAULT 0,
        content TEXT NOT NULL,
        UNIQUE (document_group_id, version_number)
    )
    """,
    """
    CREATE TABLE document_chunks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        document_id BIGINT NOT NULL,
        chunk_index INT NOT NULL,
        page_number INT,
        heading_path VARCHAR(1000),
        content TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE ingestion_jobs (
        id CHAR(36) PRIMARY KEY,
        knowledge_base_id INTEGER NOT NULL DEFAULT 1,
        status VARCHAR(32) NOT NULL,
        total_files INT NOT NULL,
        completed_files INT NOT NULL,
        failed_files INT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE ingestion_job_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id CHAR(36) NOT NULL,
        ordinal INT NOT NULL,
        filename VARCHAR(255) NOT NULL,
        content_type VARCHAR(100) NOT NULL DEFAULT 'application/octet-stream',
        payload_path VARCHAR(500),
        supersedes_document_id BIGINT,
        version_label VARCHAR(100),
        status VARCHAR(32) NOT NULL,
        stage VARCHAR(32) NOT NULL,
        attempt_count INT NOT NULL DEFAULT 0,
        max_attempts INT NOT NULL DEFAULT 3,
        next_attempt_at TIMESTAMP,
        document_id BIGINT,
        parser VARCHAR(32),
        chunk_count INT,
        index_status VARCHAR(32),
        error_message VARCHAR(1000),
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (job_id, ordinal)
    )
    """,
]


if __name__ == "__main__":
    unittest.main()
