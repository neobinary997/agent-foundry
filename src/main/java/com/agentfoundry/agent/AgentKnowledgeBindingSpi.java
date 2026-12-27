package com.agentfoundry.agent;

import com.agentfoundry.knowledge.AgentKnowledgeAccess;
import com.agentfoundry.knowledge.KnowledgeBaseBindingLookup;
import org.springframework.stereotype.Component;

import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;

@Component
class AgentKnowledgeBindingSpi implements KnowledgeBaseBindingLookup, AgentKnowledgeAccess {

    private final AgentMapper agentMapper;

    AgentKnowledgeBindingSpi(AgentMapper agentMapper) {
        this.agentMapper = agentMapper;
    }

    @Override
    public Map<Long, List<String>> findBoundAgentNames(Collection<Long> baseIds) {
        if (baseIds == null || baseIds.isEmpty()) {
            return Map.of();
        }
        List<Long> ids = baseIds.stream().filter(id -> id != null && id > 0).distinct().toList();
        if (ids.isEmpty()) {
            return Map.of();
        }
        return agentMapper.findKnowledgeBindings(ids).stream()
                .collect(Collectors.groupingBy(
                        AgentMapper.KnowledgeBinding::baseId,
                        LinkedHashMap::new,
                        Collectors.mapping(AgentMapper.KnowledgeBinding::agentName, Collectors.toList())
                ));
    }

    @Override
    public boolean hasBoundAgents(long baseId) {
        return !agentMapper.findKnowledgeBindings(List.of(baseId)).isEmpty();
    }

    @Override
    public Set<Long> filterActiveBoundBaseIds(long agentId, Collection<Long> candidateBaseIds) {
        if (candidateBaseIds == null || candidateBaseIds.isEmpty()) {
            return Set.of();
        }
        List<Long> ids = candidateBaseIds.stream().filter(id -> id != null && id > 0).distinct().toList();
        if (ids.isEmpty()) {
            return Set.of();
        }
        return new LinkedHashSet<>(agentMapper.findActiveBoundKnowledgeBaseIds(agentId, ids));
    }
}
