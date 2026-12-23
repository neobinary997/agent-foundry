package com.agentfoundry.runtime;

import com.agentfoundry.gateway.CancellationToken;

public interface AgentExecutor {

    AgentRuntimeType runtimeType();

    AgentRunResult execute(
            AgentExecutionContext context,
            AgentEventListener listener,
            CancellationToken cancellationToken
    );
}
