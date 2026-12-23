package com.agentfoundry.runtime;

@FunctionalInterface
public interface AgentEventListener {

    AgentEventListener NOOP = event -> {
    };

    void onEvent(AgentEvent event);
}
