ALTER TABLE agent
    ADD COLUMN knowledge_top_k INT NOT NULL DEFAULT 5 CHECK (knowledge_top_k BETWEEN 1 AND 20),
    ADD COLUMN knowledge_min_score DOUBLE PRECISION NOT NULL DEFAULT 0.3 CHECK (knowledge_min_score BETWEEN -1 AND 1),
    ADD COLUMN knowledge_max_chars INT NOT NULL DEFAULT 6000 CHECK (knowledge_max_chars BETWEEN 100 AND 50000);

ALTER TABLE agent_run ADD COLUMN knowledge_json TEXT;
