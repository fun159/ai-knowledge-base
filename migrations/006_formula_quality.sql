ALTER TABLE documents
    ADD COLUMN unresolved_formula_count INT NOT NULL DEFAULT 0 AFTER file_size_bytes;
