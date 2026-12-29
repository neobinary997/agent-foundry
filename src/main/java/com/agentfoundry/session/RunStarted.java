package com.agentfoundry.session;

import com.agentfoundry.runtime.api.AgentEvent;

public record RunStarted(long runId, long sessionId, long queueMs) implements AgentEvent.Extension {
    public RunStarted(long runId, long sessionId) {
        this(runId, sessionId, 0);
    }

    @Override public String eventType() { return "run_started"; }
}
