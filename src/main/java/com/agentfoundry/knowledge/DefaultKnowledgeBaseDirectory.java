package com.agentfoundry.knowledge;

import org.springframework.stereotype.Component;

import java.util.List;
import java.util.Set;

@Component
class DefaultKnowledgeBaseDirectory implements KnowledgeBaseDirectory {

    private final KnowledgeMapper mapper;

    private final KnowledgeRetrievalMapper retrieval;

    DefaultKnowledgeBaseDirectory(KnowledgeMapper mapper, KnowledgeRetrievalMapper retrieval) {
        this.mapper = mapper;
        this.retrieval = retrieval;
    }

    @Override
    public List<Long> enabledIds(List<Long> ids) {
        if (ids.isEmpty()) return List.of();
        return retrieval.targets(ids).stream().map(KnowledgeRetrievalMapper.Target::baseId).toList();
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
