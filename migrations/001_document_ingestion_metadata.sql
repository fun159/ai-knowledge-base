ALTER TABLE documents
    MODIFY COLUMN file_type VARCHAR(100) NOT NULL,
    ADD COLUMN parser VARCHAR(32) NOT NULL DEFAULT 'plain_text' AFTER file_type,
    ADD COLUMN file_size_bytes BIGINT NOT NULL DEFAULT 0 AFTER parser;

CREATE INDEX idx_document_chunks_document_id
    ON document_chunks(document_id);
