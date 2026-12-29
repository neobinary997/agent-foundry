package com.agentfoundry.model;

import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.LlmResponse;
import com.agentfoundry.runtime.api.LlmStreamHandler;

public interface LlmClient {

    LlmProtocol protocol();

    LlmResponse streamChat(
            LlmRequest request,
            LlmStreamHandler handler,
            CancellationToken cancellationToken
    );
}
