package com.agentfoundry.mcp;

public record McpServerSummary(
        long id,
        String name,
        String transportType,
        String syncStatus,
        boolean enabled
) {
}
