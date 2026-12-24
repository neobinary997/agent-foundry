-- 既有模型均按对话模型升级。向量模型的 context_window 表示单条输入上限。
ALTER TABLE llm_model
    ADD COLUMN model_type VARCHAR(16) NOT NULL DEFAULT 'CHAT',
    ADD COLUMN embedding_dimension INT,
    ADD CONSTRAINT ck_llm_model_capabilities CHECK (
        (model_type = 'CHAT' AND embedding_dimension IS NULL)
        OR
        (model_type = 'EMBEDDING' AND embedding_dimension IS NOT NULL
            AND embedding_dimension BETWEEN 1 AND 16000 AND context_window > 0
            AND max_output_tokens IS NULL AND NOT support_tools AND NOT support_reasoning)
    );
