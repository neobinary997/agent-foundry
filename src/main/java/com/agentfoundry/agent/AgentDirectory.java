package com.agentfoundry.agent;

import java.util.Collection;
import java.util.Map;
import java.util.Optional;

public interface AgentDirectory {

    boolean lockForBinding(long agentId);

    boolean exists(long agentId);

    Optional<AgentSummary> findSummary(long agentId);

    Map<Long, AgentSummary> findSummariesByIds(Collection<Long> agentIds);

    Optional<AgentRuntimeSpec> findRuntimeSpec(long agentId);
}
