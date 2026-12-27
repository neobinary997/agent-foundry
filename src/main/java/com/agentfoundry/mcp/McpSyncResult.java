package com.agentfoundry.mcp;


import java.time.LocalDateTime;
import java.util.List;

public record McpSyncResult(
        boolean success,
        int toolsCount,
        List<McpToolDescriptor> tools,
        long durationMs,
        LocalDateTime syncedAt,
        String errorMessage
) {
}
