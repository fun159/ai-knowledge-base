CREATE TABLE IF NOT EXISTS evaluation_cases (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    question TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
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
