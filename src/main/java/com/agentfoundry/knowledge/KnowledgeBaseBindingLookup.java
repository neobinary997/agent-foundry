package com.agentfoundry.knowledge;

import java.util.Collection;
import java.util.List;
import java.util.Map;

public interface KnowledgeBaseBindingLookup {

    Map<Long, List<String>> findBoundAgentNames(Collection<Long> baseIds);

    boolean hasBoundAgents(long baseId);
}
