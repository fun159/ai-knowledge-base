CREATE TABLE users (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    username VARCHAR(100) NOT NULL UNIQUE,
    display_name VARCHAR(100) NOT NULL,
    platform_role VARCHAR(20) NOT NULL DEFAULT 'member',
    api_key_hash CHAR(64) NULL UNIQUE,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO users (username, display_name, platform_role)
VALUES ('local-admin', '本地管理员', 'admin');

CREATE TABLE knowledge_bases (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(120) NOT NULL,
    description VARCHAR(500) NULL,
    owner_user_id BIGINT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_knowledge_bases_owner
        FOREIGN KEY (owner_user_id) REFERENCES users(id)
);

INSERT INTO knowledge_bases (name, description, owner_user_id)
SELECT '默认知识库', '迁移前已有文档与评测数据', id
FROM users WHERE username = 'local-admin';

CREATE TABLE knowledge_base_members (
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

INSERT INTO knowledge_base_members (knowledge_base_id, user_id, membership_role)
SELECT kb.id, u.id, 'owner'
FROM knowledge_bases kb
JOIN users u ON u.id = kb.owner_user_id;

ALTER TABLE documents ADD COLUMN knowledge_base_id BIGINT NULL AFTER id;
ALTER TABLE ingestion_jobs ADD COLUMN knowledge_base_id BIGINT NULL AFTER id;
ALTER TABLE chat_history ADD COLUMN knowledge_base_id BIGINT NULL AFTER id;
ALTER TABLE evaluation_cases ADD COLUMN knowledge_base_id BIGINT NULL AFTER id;

SET @default_knowledge_base_id = (
    SELECT id FROM knowledge_bases ORDER BY id LIMIT 1
);

UPDATE documents SET knowledge_base_id = @default_knowledge_base_id;
UPDATE ingestion_jobs SET knowledge_base_id = @default_knowledge_base_id;
UPDATE chat_history SET knowledge_base_id = @default_knowledge_base_id;
UPDATE evaluation_cases SET knowledge_base_id = @default_knowledge_base_id;

ALTER TABLE documents
    MODIFY COLUMN knowledge_base_id BIGINT NOT NULL,
    ADD KEY idx_documents_knowledge_base_current (knowledge_base_id, is_current),
    ADD CONSTRAINT fk_documents_knowledge_base
        FOREIGN KEY (knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE;

ALTER TABLE ingestion_jobs
    MODIFY COLUMN knowledge_base_id BIGINT NOT NULL,
    ADD KEY idx_ingestion_jobs_knowledge_base (knowledge_base_id),
    ADD CONSTRAINT fk_ingestion_jobs_knowledge_base
        FOREIGN KEY (knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE;

ALTER TABLE chat_history
    MODIFY COLUMN knowledge_base_id BIGINT NOT NULL,
    ADD KEY idx_chat_history_knowledge_base (knowledge_base_id, created_at),
    ADD CONSTRAINT fk_chat_history_knowledge_base
        FOREIGN KEY (knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE;

ALTER TABLE evaluation_cases
    MODIFY COLUMN knowledge_base_id BIGINT NOT NULL,
    ADD KEY idx_evaluation_cases_knowledge_base (knowledge_base_id),
    ADD CONSTRAINT fk_evaluation_cases_knowledge_base
        FOREIGN KEY (knowledge_base_id) REFERENCES knowledge_bases(id) ON DELETE CASCADE;
