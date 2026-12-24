-- V4 及之前的知识库和任务都使用原固定长度算法。升级本身不生成索引任务。
ALTER TABLE knowledge_base
    ADD COLUMN chunk_strategy VARCHAR(16) NOT NULL DEFAULT 'FIXED'
        CHECK (chunk_strategy IN ('FIXED', 'RECURSIVE', 'MARKDOWN')),
    ADD COLUMN chunk_config_json JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(chunk_config_json) = 'object');

ALTER TABLE knowledge_index_job
    ADD COLUMN chunk_strategy VARCHAR(16) NOT NULL DEFAULT 'FIXED'
        CHECK (chunk_strategy IN ('FIXED', 'RECURSIVE', 'MARKDOWN')),
    ADD COLUMN chunk_config_json JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(chunk_config_json) = 'object'),
    ADD COLUMN max_input_tokens INT CHECK (max_input_tokens > 0);

-- 原件清理不切分。已完成任务所用的模型可能已删除，只回填仍需执行的任务。
UPDATE knowledge_index_job j
SET max_input_tokens = COALESCE(
    (SELECT m.context_window FROM llm_model m WHERE m.id = j.model_id AND m.model_type = 'EMBEDDING'),
    j.chunk_size
)
WHERE j.storage_key IS NULL AND j.status IN ('PENDING', 'PROCESSING');

ALTER TABLE knowledge_index_job
    ADD CONSTRAINT ck_job_chunk_limit CHECK (
        storage_key IS NOT NULL OR status IN ('READY', 'FAILED') OR max_input_tokens IS NOT NULL
    );
