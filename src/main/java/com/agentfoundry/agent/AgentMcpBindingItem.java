package com.agentfoundry.agent;

import java.util.List;

public record AgentMcpBindingItem(
        Long mcpServerId,
        List<String> allowedTools
) {
}
