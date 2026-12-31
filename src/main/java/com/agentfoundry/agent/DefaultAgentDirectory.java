package com.agentfoundry.agent;

import com.agentfoundry.knowledge.KnowledgeBaseDirectory;
import com.agentfoundry.mcp.McpBindingSpec;
import com.agentfoundry.mcp.ToolAllowlist;
import com.agentfoundry.skill.SkillDirectory;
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
    private final KnowledgeBaseDirectory knowledge;
    private final SkillDirectory skills;
    private final ObjectMapper objectMapper;

    DefaultAgentDirectory(
            AgentMapper agentMapper,
            AgentMcpBindingMapper bindingMapper,
            KnowledgeBaseDirectory knowledge,
            SkillDirectory skills,
            ObjectMapper objectMapper
    ) {
        this.agentMapper = agentMapper;
        this.bindingMapper = bindingMapper;
        this.knowledge = knowledge;
        this.skills = skills;
        this.objectMapper = objectMapper;
    }

    @Override
    public boolean lockForBinding(long agentId) {
        return agentMapper.lockForBinding(agentId) != null;
    }

    @Override
    public boolean exists(long agentId) {
        return findSummary(agentId).isPresent();
    }

    @Override
    public Optional<AgentSummary> findSummary(long agentId) {
        return agentMapper.findSummariesByIds(List.of(agentId)).stream().findFirst();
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
        for (AgentSummary summary : agentMapper.findSummariesByIds(ids)) {
            result.put(summary.id(), summary);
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
                knowledge.enabledIds(List.of(entity.getKnowledgeBaseIds())),
                entity.getKnowledgeMode(),
                entity.getKnowledgeTopK(),
                entity.getKnowledgeMinScore(),
                entity.getKnowledgeMaxChars(),
                bindings,
                NativeRuntimeConfig.lowReasoningEffort(objectMapper, entity.getRuntimeConfigJson()),
                skills.enabled(List.of(entity.getSkillIds()))
        ));
    }

}
