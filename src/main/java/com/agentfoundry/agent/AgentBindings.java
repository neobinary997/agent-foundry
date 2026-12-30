package com.agentfoundry.agent;

public interface AgentBindings {
    long count(long agentId);

    void detachAll(long agentId);
}
