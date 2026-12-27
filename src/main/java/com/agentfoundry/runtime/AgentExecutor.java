package com.agentfoundry.runtime;

import com.agentfoundry.common.concurrent.CancellationToken;

public interface AgentExecutor {

    AgentRuntimeType runtimeType();

    AgentRunResult execute(
            AgentExecutionContext context,
            AgentEventListener listener,
            CancellationToken cancellationToken
    );
}
