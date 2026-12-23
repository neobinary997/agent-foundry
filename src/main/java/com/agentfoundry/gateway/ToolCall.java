package com.agentfoundry.gateway;

public record ToolCall(
        String id,
        String name,
        String argumentsJson
) {
}
