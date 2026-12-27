package com.agentfoundry.knowledge;

import java.util.Collection;
import java.util.Set;

public interface AgentKnowledgeAccess {

    Set<Long> filterActiveBoundBaseIds(long agentId, Collection<Long> candidateBaseIds);
}
