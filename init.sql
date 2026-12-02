SET NAMES utf8mb4;

CREATE TABLE IF NOT EXISTS users (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    username VARCHAR(100) NOT NULL UNIQUE,
    display_name VARCHAR(100) NOT NULL,
    platform_role VARCHAR(20) NOT NULL DEFAULT 'member',
    api_key_hash CHAR(64) NULL UNIQUE,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT IGNORE INTO users (username, display_name, platform_role)
VALUES ('local-admin', '本地管理员', 'admin');

CREATE TABLE IF NOT EXISTS knowledge_bases (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(120) NOT NULL,
    description VARCHAR(500) NULL,
    owner_user_id BIGINT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_knowledge_bases_owner
        FOREIGN KEY (owner_user_id) REFERENCES users(id)
);

INSERT INTO knowledge_bases (name, description, owner_user_id)
SELECT '默认知识库', '默认企业文档空间', u.id
FROM users u
WHERE u.username = 'local-admin'
  AND NOT EXISTS (SELECT 1 FROM knowledge_bases);

CREATE TABLE IF NOT EXISTS knowledge_base_members (
    knowledge_base_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    membership_role VARCHAR(20) NOT NULL DEFAULT 'viewer',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (knowledge_base_id, user_id),
    CONSTRAINT fk_knowledge_base_members_base
        FOREIGN KEY (knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    CONSTRAINT fk_knowledge_base_members_user
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

INSERT IGNORE INTO knowledge_base_members (knowledge_base_id, user_id, membership_role)
SELECT kb.id, u.id, 'owner'
FROM knowledge_bases kb
JOIN users u ON u.id = kb.owner_user_id;

CREATE TABLE IF NOT EXISTS documents (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    knowledge_base_id BIGINT NOT NULL,
    document_group_id CHAR(36) NOT NULL,
    version_number INT NOT NULL DEFAULT 1,
    is_current BOOLEAN NOT NULL DEFAULT TRUE,
    supersedes_document_id BIGINT NULL,
    version_label VARCHAR(100) NULL,
    filename VARCHAR(255) NOT NULL,
    file_type VARCHAR(100) NOT NULL,
    parser VARCHAR(32) NOT NULL DEFAULT 'plain_text',
    file_size_bytes BIGINT NOT NULL DEFAULT 0,
    unresolved_formula_count INT NOT NULL DEFAULT 0,
    content LONGTEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_documents_group_version (document_group_id, version_number),
    KEY idx_documents_current (is_current),
    KEY idx_documents_group_current (document_group_id, is_current),
    CONSTRAINT fk_documents_supersedes
        FOREIGN KEY (supersedes_document_id) REFERENCES documents(id) ON DELETE SET NULL,
    CONSTRAINT fk_documents_knowledge_base
        FOREIGN KEY (knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS document_chunks (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    document_id BIGINT NOT NULL,
    chunk_index INT NOT NULL,
    page_number INT NULL,
    heading_path VARCHAR(1000) NULL,
    content TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (document_id)
        REFERENCES documents(id)
        ON DELETE CASCADE
);

CREATE INDEX idx_document_chunks_document_id
    ON document_chunks(document_id);

CREATE TABLE IF NOT EXISTS chat_history (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    knowledge_base_id BIGINT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    citations_json LONGTEXT NULL,
    citation_status VARCHAR(32) NOT NULL DEFAULT 'legacy',
    abstained BOOLEAN NOT NULL DEFAULT FALSE,
    retrieval_mode VARCHAR(64) NULL,
    model_name VARCHAR(100) NULL,
    retrieval_latency_ms FLOAT NULL,
    generation_latency_ms FLOAT NULL,
    total_latency_ms FLOAT NULL,
    prompt_tokens INT NULL,
    completion_tokens INT NULL,
    retry_count INT NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    KEY idx_chat_history_knowledge_base (knowledge_base_id, created_at),
    CONSTRAINT fk_chat_history_knowledge_base
        FOREIGN KEY (knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS answer_evaluations (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    chat_id BIGINT NOT NULL UNIQUE,
    faithfulness_score TINYINT NOT NULL,
    completeness_score TINYINT NOT NULL,
    citation_correct BOOLEAN NOT NULL,
    hallucination BOOLEAN NOT NULL,
    notes VARCHAR(2000) NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_answer_evaluations_chat
        FOREIGN KEY (chat_id) REFERENCES chat_history(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS ingestion_jobs (
    id CHAR(36) PRIMARY KEY,
    knowledge_base_id BIGINT NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'queued',
    total_files INT NOT NULL,
    completed_files INT NOT NULL DEFAULT 0,
    failed_files INT NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    KEY idx_ingestion_jobs_knowledge_base (knowledge_base_id),
    CONSTRAINT fk_ingestion_jobs_knowledge_base
        FOREIGN KEY (knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS ingestion_job_items (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    job_id CHAR(36) NOT NULL,
    ordinal INT NOT NULL,
    filename VARCHAR(255) NOT NULL,
    content_type VARCHAR(100) NOT NULL DEFAULT 'application/octet-stream',
    payload_path VARCHAR(500) NULL,
    supersedes_document_id BIGINT NULL,
    version_label VARCHAR(100) NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'queued',
    stage VARCHAR(32) NOT NULL DEFAULT 'queued',
    attempt_count INT NOT NULL DEFAULT 0,
    max_attempts INT NOT NULL DEFAULT 3,
    next_attempt_at TIMESTAMP NULL,
    document_id BIGINT NULL,
    parser VARCHAR(32) NULL,
    chunk_count INT NULL,
    index_status VARCHAR(32) NULL,
    error_message VARCHAR(1000) NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_ingestion_job_ordinal (job_id, ordinal),
    KEY idx_ingestion_job_items_job_id (job_id),
    KEY idx_ingestion_job_items_retry (status, next_attempt_at),
    CONSTRAINT fk_ingestion_job_items_job
        FOREIGN KEY (job_id) REFERENCES ingestion_jobs(id) ON DELETE CASCADE,
    CONSTRAINT fk_ingestion_job_items_document
        FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE SET NULL,
    CONSTRAINT fk_ingestion_job_items_supersedes
        FOREIGN KEY (supersedes_document_id) REFERENCES documents(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS evaluation_cases (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    knowledge_base_id BIGINT NOT NULL,
    question TEXT NOT NULL,
    category VARCHAR(32) NOT NULL DEFAULT 'fact',
    answerable BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    KEY idx_evaluation_cases_knowledge_base (knowledge_base_id),
    CONSTRAINT fk_evaluation_cases_knowledge_base
        FOREIGN KEY (knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS evaluation_case_sources (
    case_id BIGINT NOT NULL,
    chunk_id BIGINT NOT NULL,
    PRIMARY KEY (case_id, chunk_id),
    CONSTRAINT fk_evaluation_sources_case
        FOREIGN KEY (case_id) REFERENCES evaluation_cases(id) ON DELETE CASCADE,
    CONSTRAINT fk_evaluation_sources_chunk
        FOREIGN KEY (chunk_id) REFERENCES document_chunks(id) ON DELETE CASCADE
);
