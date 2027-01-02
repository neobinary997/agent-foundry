-- Run only on the local experiment database. No message bodies, provider IDs or arguments leave PostgreSQL.
\set ON_ERROR_STOP on
\if :{?sample}
  \set first :sample
  \set last :sample
\else
  \set first 94
  \set last 95
\endif
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT count(*) AS public_tables,
       count(*) FILTER (WHERE table_name ~ '(event|step|attempt)') AS event_step_attempt_tables
FROM information_schema.tables WHERE table_schema = 'public';

SELECT r.id, s.source_type, r.status, r.steps_count, r.tool_calls_count, r.prompt_tokens, r.completion_tokens,
       r.duration_ms, round(1000*extract(epoch FROM r.started_at-r.created_at)) AS created_to_start_ms,
       round(1000*extract(epoch FROM r.finished_at-r.started_at)) AS start_to_finish_ms,
       (SELECT count(*) FROM chat_message h WHERE h.session_id=r.session_id AND h.id<u.id) AS prior,
       length(u.content) AS user_chars, EXISTS (
         SELECT FROM agent_skill_binding b JOIN skill k ON k.id=b.skill_id
         WHERE b.agent_id=r.agent_id AND starts_with(ltrim(u.content),'/'||k.name||' ')
       ) AS matches_bound_command,
       r.knowledge_json IS NOT NULL AS knowledge_trace, a.updated_at<=r.started_at AS agent_not_newer,
       m.updated_at<=r.started_at AS model_not_newer, p.protocol, m.context_window,
       a.temperature, a.max_tokens, a.max_steps, a.run_timeout_seconds, a.history_window_size,
       a.tool_result_max_chars, length(a.system_prompt) AS system_chars,
       (SELECT count(*) FROM agent_knowledge_binding kb WHERE kb.agent_id=r.agent_id) AS kb_count,
       (SELECT count(*) FROM agent_mcp_binding b JOIN mcp_server ms ON ms.id=b.mcp_server_id
        CROSS JOIN LATERAL jsonb_array_elements(ms.cached_tools_json::jsonb) x
        WHERE b.agent_id=r.agent_id AND b.allowed_tools_json IS NULL AND ms.id=8
          AND ms.last_synced_at<=r.started_at AND x->>'readOnlyHint'='true') AS read_only_hints,
       coalesce(a.runtime_config_json::jsonb->>'reasoningEffort'='low',false) AS low_effort
FROM agent_run r JOIN chat_session s ON s.id=r.session_id JOIN chat_message u ON u.id=r.trigger_msg_id
LEFT JOIN agent a ON a.id=r.agent_id LEFT JOIN llm_model m ON m.id=r.model_id
LEFT JOIN llm_provider p ON p.id=m.provider_id WHERE r.id IN (:'first'::bigint, :'last'::bigint) ORDER BY r.id;

WITH calls AS (
  SELECT m.run_id, m.id, m.created_at, c->>'id' AS call_id, c->>'name' AS name,
         CASE WHEN (c->>'argumentsJson') IS JSON OBJECT THEN (c->>'argumentsJson')::jsonb END AS args, i
  FROM chat_message m CROSS JOIN LATERAL jsonb_array_elements(m.tool_calls_json::jsonb) WITH ORDINALITY t(c,i)
  WHERE m.run_id IN (:'first'::bigint, :'last'::bigint) AND m.role='ASSISTANT'
)
SELECT c.run_id, dense_rank() OVER (PARTITION BY c.run_id ORDER BY c.id) AS call_group,
       c.i-1 AS call_index, c.id AS request_row, t.id AS result_row,
       CASE c.name WHEN 'load_skill' THEN 'load_skill' WHEN 'read_skill_resource' THEN 'read_skill_resource'
         WHEN 'mcp_8__list_logistics_anomalies' THEN 'list'
         WHEN 'mcp_8__get_order_logistics_detail' THEN 'detail'
         WHEN 'mcp_8__get_order_service_history' THEN 'history' ELSE 'unknown' END AS tool,
       CASE WHEN c.args->>'order_id' ~ '^SYN-0(0[1-9]|1[0-2])$' THEN c.args->>'order_id' END AS synthetic_id,
       CASE WHEN c.args ? 'snapshot_id' THEN EXISTS (
         SELECT FROM chat_message l WHERE l.run_id=c.run_id AND l.id<c.id AND l.role='TOOL'
           AND l.tool_name='mcp_8__list_logistics_anomalies'
           AND position(nullif(c.args->>'snapshot_id','') IN l.content)>0
       ) END AS snapshot_marker,
       round(1000*extract(epoch FROM c.created_at-r.started_at)) AS at_ms,
       round(1000*extract(epoch FROM t.created_at-c.created_at)) AS gap_ms,
       length(t.content) AS stored_chars, t.is_tool_error, t.content LIKE '%metrics%' AS metrics_marker,
       CASE WHEN c.name='load_skill' THEN substring(t.content FROM ' v([0-9]+)') END AS skill_version
FROM calls c JOIN agent_run r ON r.id=c.run_id
LEFT JOIN chat_message t ON t.run_id=c.run_id AND t.role='TOOL' AND t.tool_call_id=c.call_id AND t.tool_name=c.name
  AND t.id>c.id AND NOT EXISTS (
    SELECT FROM chat_message n WHERE n.run_id=c.run_id AND n.id>c.id AND n.id<t.id AND n.role='ASSISTANT'
  )
ORDER BY c.run_id,c.id,c.i;

SELECT m.run_id, m.id AS final_row, length(m.content) AS final_chars,
       round(1000*extract(epoch FROM m.created_at-max(t.created_at))) AS last_result_to_final_ms,
       m.content LIKE '%192%' AS has192, m.content LIKE '%216%' AS has216, m.content LIKE '%48%' AS has48
FROM chat_message m JOIN chat_message t ON m.run_id=t.run_id AND t.role='TOOL' AND t.id<m.id
WHERE m.run_id IN (:'first'::bigint, :'last'::bigint) AND m.role='ASSISTANT' AND m.tool_calls_json IS NULL
GROUP BY m.id ORDER BY m.id;
ROLLBACK;
