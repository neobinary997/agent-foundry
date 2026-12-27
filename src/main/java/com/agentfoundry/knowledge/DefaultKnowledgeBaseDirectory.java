package com.agentfoundry.knowledge;

import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Set;

@Component
class DefaultKnowledgeBaseDirectory implements KnowledgeBaseDirectory {

    private final KnowledgeMapper mapper;

    DefaultKnowledgeBaseDirectory(KnowledgeMapper mapper) {
        this.mapper = mapper;
    }

    @Override
    public List<Long> lockBindableBases(List<Long> candidateIds, Set<Long> keepAllowedIds) {
        if (candidateIds == null || candidateIds.isEmpty()) {
            return List.of();
        }
        List<Long> keep = keepAllowedIds == null || keepAllowedIds.isEmpty()
                ? List.of()
                : List.copyOf(keepAllowedIds);
        return mapper.lockBindableBases(candidateIds, keep);
    }
}
