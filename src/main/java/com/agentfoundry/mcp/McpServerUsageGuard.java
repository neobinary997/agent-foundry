package com.agentfoundry.mcp;

public interface McpServerUsageGuard {

    void ensureCanDelete(long mcpServerId);
}
