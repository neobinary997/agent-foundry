package com.agentfoundry.runtime.api;

@FunctionalInterface
public interface AgentEventListener {

    AgentEventListener NOOP = event -> {
    };

    void onEvent(AgentEvent event);
}
