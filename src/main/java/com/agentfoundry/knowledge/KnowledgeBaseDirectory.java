package com.agentfoundry.knowledge;

import java.util.List;
import java.util.Set;

public interface KnowledgeBaseDirectory {

    List<Long> enabledIds(List<Long> ids);

    /**
     * Locks candidate knowledge bases for binding under the caller's active transaction.
     * Returns only IDs that exist and are either enabled or already present in {@code keepAllowedIds}.
     */
    List<Long> lockBindableBases(List<Long> candidateIds, Set<Long> keepAllowedIds);
}
