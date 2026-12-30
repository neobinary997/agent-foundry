package com.agentfoundry.mcp;

public interface McpServerBindings {
    long count(long mcpServerId);

    void detachAll(long mcpServerId);
}
