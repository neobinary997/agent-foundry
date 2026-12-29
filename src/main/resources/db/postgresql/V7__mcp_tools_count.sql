-- The cached JSON is a tool array. Invalid and empty legacy payloads have no usable tools.
ALTER TABLE mcp_server ADD COLUMN tools_count INT GENERATED ALWAYS AS (
    CASE WHEN cached_tools_json IS JSON ARRAY THEN json_array_length(cached_tools_json::json)
         ELSE 0 END
) STORED;
