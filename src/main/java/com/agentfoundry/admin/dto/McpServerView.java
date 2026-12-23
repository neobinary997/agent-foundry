package com.agentfoundry.admin.dto;

import com.agentfoundry.mcp.McpToolDescriptor;

import java.time.LocalDateTime;
import java.util.List;

public record McpServerView(
        Long id,
        String name,
        String description,
        String transportType,
        String endpointUrl,
        boolean hasAuthHeaders,
        List<String> authHeaderKeys,
        int timeoutSeconds,
        String syncStatus,
        LocalDateTime lastSyncedAt,
        String lastError,
        int toolsCount,
        List<McpToolDescriptor> cachedTools,
        boolean enabled,
        LocalDateTime createdAt,
        LocalDateTime updatedAt
) {
}
