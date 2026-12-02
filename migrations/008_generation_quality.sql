ALTER TABLE chat_history
    ADD COLUMN model_name VARCHAR(100) NULL AFTER retrieval_mode,
    ADD COLUMN retrieval_latency_ms FLOAT NULL AFTER model_name,
    ADD COLUMN generation_latency_ms FLOAT NULL AFTER retrieval_latency_ms,
    ADD COLUMN total_latency_ms FLOAT NULL AFTER generation_latency_ms,
    ADD COLUMN prompt_tokens INT NULL AFTER total_latency_ms,
    ADD COLUMN completion_tokens INT NULL AFTER prompt_tokens,
    ADD COLUMN retry_count INT NOT NULL DEFAULT 0 AFTER completion_tokens;

CREATE TABLE answer_evaluations (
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
