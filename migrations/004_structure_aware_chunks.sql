ALTER TABLE document_chunks
    ADD COLUMN heading_path VARCHAR(1000) NULL AFTER chunk_index;
