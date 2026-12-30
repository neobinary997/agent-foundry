package com.agentfoundry.mcp;

import org.springframework.stereotype.Component;

import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

@Component
class DefaultMcpServerDirectory implements McpServerDirectory {

    private final McpServerMapper mapper;

    DefaultMcpServerDirectory(McpServerMapper mapper) {
        this.mapper = mapper;
    }

    @Override
    public Set<Long> lockForBinding(Collection<Long> ids) {
        return ids.isEmpty() ? Set.of() : Set.copyOf(mapper.lockForBinding(List.copyOf(ids)));
    }

    @Override
    public Map<Long, McpServerSummary> findByIds(Collection<Long> mcpServerIds) {
        if (mcpServerIds == null || mcpServerIds.isEmpty()) {
            return Map.of();
        }
        List<Long> ids = mcpServerIds.stream().filter(id -> id != null && id > 0).distinct().toList();
        if (ids.isEmpty()) {
            return Map.of();
        }
        Map<Long, McpServerSummary> result = new LinkedHashMap<>();
        for (McpServerSummary summary : mapper.findSummariesByIds(ids)) {
            result.put(summary.id(), summary);
        }
        return result;
    }
}
