ALTER TABLE document_chunks
    ADD COLUMN page_number INT NULL AFTER chunk_index;

ALTER TABLE chat_history
    ADD COLUMN citations_json LONGTEXT NULL AFTER answer,
    ADD COLUMN citation_status VARCHAR(32) NOT NULL DEFAULT 'legacy' AFTER citations_json,
    ADD COLUMN abstained BOOLEAN NOT NULL DEFAULT FALSE AFTER citation_status,
    ADD COLUMN retrieval_mode VARCHAR(64) NULL AFTER abstained;
