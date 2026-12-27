package com.agentfoundry.agent;

public record AgentSummary(
        long id,
        String name,
        boolean enabled
) {
}
