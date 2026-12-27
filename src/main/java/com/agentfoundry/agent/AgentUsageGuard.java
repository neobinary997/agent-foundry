package com.agentfoundry.agent;

public interface AgentUsageGuard {

    void ensureCanDelete(long agentId);
}
