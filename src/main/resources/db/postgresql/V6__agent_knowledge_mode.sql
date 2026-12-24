ALTER TABLE agent
    ADD COLUMN knowledge_mode VARCHAR(16) NOT NULL DEFAULT 'AUTO'
        CHECK (knowledge_mode IN ('AUTO', 'TOOL'));
