package com.agentfoundry.assembly;

import com.agentfoundry.runtime.api.AgentEvent;

record RetrievalStarted() implements AgentEvent.Extension {
    @Override public String eventType() { return "retrieval_started"; }
}
