package com.agentfoundry.knowledge;

import java.util.Collection;
import java.util.List;
import java.util.Map;

public interface KnowledgeBaseBindings {

    Map<Long, List<String>> findBoundAgentNames(Collection<Long> baseIds);

    void detachAll(long baseId);
}
