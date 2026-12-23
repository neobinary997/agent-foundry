package com.agentfoundry.gateway;

import org.springframework.stereotype.Component;

import java.util.EnumMap;
import java.util.List;
import java.util.Map;

@Component
public class LlmClientRegistry {

    private final Map<LlmProtocol, LlmClient> clients = new EnumMap<>(LlmProtocol.class);

    public LlmClientRegistry(List<LlmClient> clientList) {
        for (LlmClient client : clientList) {
            clients.put(client.protocol(), client);
        }
    }

    public LlmClient getClient(LlmProtocol protocol) {
        LlmClient client = clients.get(protocol);
        if (client == null) {
            throw new IllegalArgumentException("Unsupported LLM protocol: " + protocol);
        }
        return client;
    }
}
