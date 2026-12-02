ALTER TABLE evaluation_cases
    ADD COLUMN category VARCHAR(32) NOT NULL DEFAULT 'fact' AFTER question,
    ADD COLUMN answerable BOOLEAN NOT NULL DEFAULT TRUE AFTER category;
