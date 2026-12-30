package com.agentfoundry.mcp;

import java.util.Collection;
import java.util.Map;
import java.util.Set;

public interface McpServerDirectory {

    Set<Long> lockForBinding(Collection<Long> ids);

    Map<Long, McpServerSummary> findByIds(Collection<Long> mcpServerIds);
}
