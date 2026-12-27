package com.agentfoundry.agent;

import com.agentfoundry.mcp.McpBindingSpec;
import com.agentfoundry.mcp.ToolAllowlist;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;

@Component
class DefaultAgentDirectory implements AgentDirectory {

    private final AgentMapper agentMapper;
    private final AgentMcpBindingMapper bindingMapper;
    private final ObjectMapper objectMapper;

    DefaultAgentDirectory(
            AgentMapper agentMapper,
            AgentMcpBindingMapper bindingMapper,
            ObjectMapper objectMapper
    ) {
        this.agentMapper = agentMapper;
        this.bindingMapper = bindingMapper;
        this.objectMapper = objectMapper;
    }

    @Override
    public boolean exists(long agentId) {
        return agentMapper.findById(agentId) != null;
    }

    @Override
    public Optional<AgentSummary> findSummary(long agentId) {
        AgentEntity entity = agentMapper.findById(agentId);
        return entity == null ? Optional.empty() : Optional.of(toSummary(entity));
    }

    @Override
    public Map<Long, AgentSummary> findSummariesByIds(Collection<Long> agentIds) {
        if (agentIds == null || agentIds.isEmpty()) {
            return Map.of();
        }
        List<Long> ids = agentIds.stream().filter(id -> id != null && id > 0).distinct().toList();
        if (ids.isEmpty()) {
            return Map.of();
        }
        Map<Long, AgentSummary> result = new LinkedHashMap<>();
        for (AgentEntity entity : agentMapper.findByIds(ids)) {
            result.put(entity.getId(), toSummary(entity));
        }
        return result;
    }

    @Override
    public Optional<AgentRuntimeSpec> findRuntimeSpec(long agentId) {
        AgentEntity entity = agentMapper.findById(agentId);
        if (entity == null) {
            return Optional.empty();
        }
        List<AgentMcpBindingEntity> rawBindings = bindingMapper.findByAgentId(agentId);
        List<McpBindingSpec> bindings = rawBindings == null ? List.of() : rawBindings.stream()
                .map(b -> {
                    List<String> parsed = ToolAllowlist.parse(objectMapper, b.getAllowedToolsJson());
                    Set<String> allowed = parsed == null ? null : new LinkedHashSet<>(parsed);
                    return new McpBindingSpec(b.getMcpServerId(), allowed);
                })
                .toList();
        return Optional.of(new AgentRuntimeSpec(
                entity.getId(),
                entity.getName(),
                entity.getRuntimeType(),
                entity.getModelId(),
                entity.getSystemPrompt(),
                entity.getTemperature(),
                entity.getMaxTokens(),
                entity.getMaxSteps() != null ? entity.getMaxSteps() : 10,
                entity.getRunTimeoutSeconds() != null ? entity.getRunTimeoutSeconds() : 180,
                entity.getToolResultMaxChars() != null ? entity.getToolResultMaxChars() : 8000,
                entity.getHistoryWindowSize() != null ? entity.getHistoryWindowSize() : 20,
                Boolean.TRUE.equals(entity.getEnabled()),
                List.of(entity.getKnowledgeBaseIds()),
                entity.getKnowledgeMode(),
                entity.getKnowledgeTopK(),
                entity.getKnowledgeMinScore(),
                entity.getKnowledgeMaxChars(),
                bindings
        ));
    }

    private static AgentSummary toSummary(AgentEntity entity) {
        return new AgentSummary(entity.getId(), entity.getName(), Boolean.TRUE.equals(entity.getEnabled()));
    }
}
