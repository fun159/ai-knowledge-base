ALTER TABLE documents
    ADD COLUMN document_group_id CHAR(36) NULL AFTER id,
    ADD COLUMN version_number INT NOT NULL DEFAULT 1 AFTER document_group_id,
    ADD COLUMN is_current BOOLEAN NOT NULL DEFAULT TRUE AFTER version_number,
    ADD COLUMN supersedes_document_id BIGINT NULL AFTER is_current,
    ADD COLUMN version_label VARCHAR(100) NULL AFTER supersedes_document_id;

UPDATE documents
SET document_group_id = UUID()
WHERE document_group_id IS NULL;

ALTER TABLE documents
    MODIFY COLUMN document_group_id CHAR(36) NOT NULL,
    ADD UNIQUE KEY uq_documents_group_version (document_group_id, version_number),
    ADD KEY idx_documents_current (is_current),
    ADD KEY idx_documents_group_current (document_group_id, is_current),
    ADD CONSTRAINT fk_documents_supersedes
        FOREIGN KEY (supersedes_document_id) REFERENCES documents(id) ON DELETE SET NULL;
