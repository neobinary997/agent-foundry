package com.agentfoundry.runtime;

import com.agentfoundry.runtime.api.AgentEventListener;
import com.agentfoundry.runtime.api.AgentRunResult;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.ChatModel;
import com.agentfoundry.runtime.api.RunContext;
import com.agentfoundry.runtime.api.RunDeadline;
import com.agentfoundry.runtime.internal.AgentLoop;

import java.util.Objects;

/** Public SDK entry point. No container, platform configuration or storage is required. */
public final class AgentRuntime {
    private final ChatModel model;

    public AgentRuntime(ChatModel model) {
        this.model = Objects.requireNonNull(model);
    }

    public AgentRunResult execute(RunContext context, AgentEventListener listener, CancellationToken token) {
        var cancellation = Objects.requireNonNullElseGet(token, CancellationToken::none);
        try (var budget = new RunDeadline(context.options().runTimeoutSeconds(), cancellation)) {
            return executeWithin(context, listener, budget);
        }
    }

    public AgentRunResult executeWithin(RunContext context, AgentEventListener listener, RunDeadline budget) {
        return new AgentLoop(model, context, Objects.requireNonNullElse(listener, AgentEventListener.NOOP), budget).execute();
    }
}
