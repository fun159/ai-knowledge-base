ALTER TABLE ingestion_job_items
    ADD COLUMN content_type VARCHAR(100) NOT NULL
        DEFAULT 'application/octet-stream' AFTER filename,
    ADD COLUMN payload_path VARCHAR(500) NULL AFTER content_type,
    ADD COLUMN supersedes_document_id BIGINT NULL AFTER payload_path,
    ADD COLUMN version_label VARCHAR(100) NULL AFTER supersedes_document_id,
    ADD COLUMN attempt_count INT NOT NULL DEFAULT 0 AFTER stage,
    ADD COLUMN max_attempts INT NOT NULL DEFAULT 3 AFTER attempt_count,
    ADD COLUMN next_attempt_at TIMESTAMP NULL AFTER max_attempts,
    ADD KEY idx_ingestion_job_items_retry (status, next_attempt_at),
    ADD CONSTRAINT fk_ingestion_job_items_supersedes
        FOREIGN KEY (supersedes_document_id) REFERENCES documents(id)
        ON DELETE SET NULL;
