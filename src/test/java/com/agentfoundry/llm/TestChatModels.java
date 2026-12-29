package com.agentfoundry.llm;

import com.agentfoundry.model.LlmClient;
import com.agentfoundry.model.LlmClientRegistry;

import java.util.List;
import java.util.Map;

import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/** Exercise real protocol binding without exposing credentials to assembly tests. */
public final class TestChatModels {
    private TestChatModels() {}

    public static ChatModelFactory factory(LlmClient client, int window, Integer outputLimit) {
        var models = mock(DefaultLlmModelDirectory.class);
        var model = new ResolvedChatModel(1L, 2L, client.protocol(), "https://api.example.com",
                "sk-test-1234", Map.of(), "gpt-4.1", window, outputLimit, 30, true, true);
        when(models.resolveEnabledChatModel(eq(1L), anyBoolean())).thenReturn(model);
        return new ChatModelFactory(models, new LlmClientRegistry(List.of(client)), 16, 48);
    }
}
