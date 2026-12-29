package com.agentfoundry.runtime.api;

/** A configured model. Make one attempt, honor cancellation and stop streaming before returning. */
@FunctionalInterface
public interface ChatModel {
    LlmResponse streamChat(ChatRequest request, LlmStreamHandler handler, CancellationToken token);
}
