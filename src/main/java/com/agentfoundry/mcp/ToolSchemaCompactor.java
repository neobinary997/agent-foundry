package com.agentfoundry.mcp;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Compacts MCP tool JSON Schemas before sending them to LLMs while leaving the raw
 * schema intact for local pre-flight validation. Removes schema meta-fields and
 * verbose machine-generated regex patterns (such as Zod UUID patterns) that burn
 * prompt tokens on every reasoning step without improving tool-call accuracy.
 */
final class ToolSchemaCompactor {

    private static final Set<String> STRIPPED_META_KEYS = Set.of("$schema", "$id", "$comment");
    private static final int MAX_MODEL_PATTERN_CHARS = 64;

    private ToolSchemaCompactor() {
    }

    static Map<String, Object> compactForModel(Map<String, Object> rawSchema) {
        if (rawSchema == null || rawSchema.isEmpty()) {
            return Map.of("type", "object", "properties", Map.of());
        }
        return compactMap(rawSchema);
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> compactMap(Map<?, ?> source) {
        boolean hasFormat = source.get("format") instanceof String f && !f.isBlank();
        Map<String, Object> out = new LinkedHashMap<>();
        for (Map.Entry<?, ?> entry : source.entrySet()) {
            if (!(entry.getKey() instanceof String key)) {
                continue;
            }
            if (STRIPPED_META_KEYS.contains(key)) {
                continue;
            }
            Object value = entry.getValue();
            if ("pattern".equals(key) && value instanceof String pattern) {
                if (hasFormat || pattern.length() > MAX_MODEL_PATTERN_CHARS) {
                    continue;
                }
            }
            out.put(key, compactValue(value));
        }
        return out;
    }

    private static Object compactValue(Object value) {
        if (value instanceof Map<?, ?> nestedMap) {
            return compactMap(nestedMap);
        }
        if (value instanceof List<?> list) {
            List<Object> compacted = new ArrayList<>(list.size());
            for (Object item : list) {
                compacted.add(compactValue(item));
            }
            return compacted;
        }
        return value;
    }
}
