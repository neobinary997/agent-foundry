package com.agentfoundry.session;

import com.agentfoundry.gateway.CancellationToken;
import com.agentfoundry.runtime.AgentRunResult;

import java.util.concurrent.CompletableFuture;

public record SessionExecutionHandle(
        long runId,
        long sessionId,
        String sessionKey,
        CancellationToken cancellationToken,
        CompletableFuture<AgentRunResult> completionFuture
) {
}
