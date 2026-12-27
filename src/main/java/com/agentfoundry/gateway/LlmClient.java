package com.agentfoundry.gateway;


import com.agentfoundry.common.concurrent.CancellationToken;
public interface LlmClient {

    LlmProtocol protocol();

    LlmResponse streamChat(
            LlmRequest request,
            LlmStreamHandler handler,
            CancellationToken cancellationToken
    );
}
