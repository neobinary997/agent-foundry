package com.agentfoundry.mcp;

import java.util.Collection;
import java.util.Map;

public interface McpServerDirectory {

    boolean exists(long mcpServerId);

    Map<Long, McpServerSummary> findByIds(Collection<Long> mcpServerIds);
}
