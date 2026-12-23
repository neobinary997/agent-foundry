package com.agentfoundry.admin.dto;

import java.util.List;

public record AgentMcpBindingView(
        Long mcpServerId,
        String mcpServerName,
        String transportType,
        String syncStatus,
        boolean mcpServerEnabled,
        List<String> allowedTools
) {
}
