package com.agentfoundry.gateway;

public interface LlmClient {

    LlmProtocol protocol();

    LlmResponse streamChat(
            LlmRequest request,
            LlmStreamHandler handler,
            CancellationToken cancellationToken
    );
}
