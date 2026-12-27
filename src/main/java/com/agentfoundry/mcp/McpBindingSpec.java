package com.agentfoundry.mcp;

import java.util.LinkedHashSet;
import java.util.Set;

public record McpBindingSpec(
        long mcpServerId,
        Set<String> allowedTools
) {
    public McpBindingSpec {
        // null means allow-all; empty set means deny-all.
        allowedTools = allowedTools == null ? null : Set.copyOf(new LinkedHashSet<>(allowedTools));
    }
}
