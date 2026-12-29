package com.agentfoundry.runtime.api;

public record ToolCall(
        String id,
        String name,
        String argumentsJson
) {
}
