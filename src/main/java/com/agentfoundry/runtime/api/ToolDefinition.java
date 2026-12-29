package com.agentfoundry.runtime.api;

import java.util.Map;

public record ToolDefinition(
        String name,
        String description,
        Map<String, Object> parametersSchema
) {
}
