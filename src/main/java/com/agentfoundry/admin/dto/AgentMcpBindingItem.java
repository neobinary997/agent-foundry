package com.agentfoundry.admin.dto;

import java.util.List;

public record AgentMcpBindingItem(
        Long mcpServerId,
        List<String> allowedTools
) {
}
