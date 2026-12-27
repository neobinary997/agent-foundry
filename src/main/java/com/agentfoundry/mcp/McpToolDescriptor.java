package com.agentfoundry.mcp;

import java.util.Map;

public record McpToolDescriptor(
        String name,
        String description,
        Map<String, Object> inputSchema,
        Boolean readOnlyHint
) {
    public McpToolDescriptor(String name, String description, Map<String, Object> inputSchema) {
        this(name, description, inputSchema, null);
    }

    public McpToolDescriptor {
        inputSchema = inputSchema == null ? Map.of("type", "object", "properties", Map.of()) : inputSchema;
    }

    public boolean isReadOnly() {
        return Boolean.TRUE.equals(readOnlyHint);
    }
}
