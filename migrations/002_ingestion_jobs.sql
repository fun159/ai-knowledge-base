CREATE TABLE IF NOT EXISTS ingestion_jobs (
    id CHAR(36) PRIMARY KEY,
    status VARCHAR(32) NOT NULL DEFAULT 'queued',
    total_files INT NOT NULL,
    completed_files INT NOT NULL DEFAULT 0,
    failed_files INT NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ingestion_job_items (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    job_id CHAR(36) NOT NULL,
    ordinal INT NOT NULL,
    filename VARCHAR(255) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'queued',
    stage VARCHAR(32) NOT NULL DEFAULT 'queued',
    document_id BIGINT NULL,
    parser VARCHAR(32) NULL,
    chunk_count INT NULL,
    index_status VARCHAR(32) NULL,
    error_message VARCHAR(1000) NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_ingestion_job_ordinal (job_id, ordinal),
    KEY idx_ingestion_job_items_job_id (job_id),
    CONSTRAINT fk_ingestion_job_items_job
        FOREIGN KEY (job_id) REFERENCES ingestion_jobs(id) ON DELETE CASCADE,
    CONSTRAINT fk_ingestion_job_items_document
        FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE SET NULL
);
