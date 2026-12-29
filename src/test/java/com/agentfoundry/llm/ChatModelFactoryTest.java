package com.agentfoundry.llm;

import com.agentfoundry.model.LlmApiException;
import com.agentfoundry.model.LlmClient;
import com.agentfoundry.model.LlmClientRegistry;
import com.agentfoundry.model.LlmProtocol;
import com.agentfoundry.model.LlmRequest;
import com.agentfoundry.model.OpenAiCompatibleLlmClient;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.ChatModel;
import com.agentfoundry.runtime.api.ChatRequest;
import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.LlmResponse;
import com.agentfoundry.runtime.api.LlmStreamHandler;
import com.agentfoundry.runtime.api.ModelException;
import com.agentfoundry.runtime.api.ModelException.Kind;
import com.agentfoundry.runtime.api.ToolChoice;
import com.agentfoundry.runtime.api.ToolDefinition;
import okhttp3.OkHttpClient;
import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import tools.jackson.databind.ObjectMapper;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.*;

class ChatModelFactoryTest {
    private final LlmClient openAi = mock(LlmClient.class);
    private final LlmClient anthropic = mock(LlmClient.class);
    private final ChatModelFactory factory;
    private final ResolvedChatModel model = resolved(LlmProtocol.OPENAI, true);

    ChatModelFactoryTest() {
        when(openAi.protocol()).thenReturn(LlmProtocol.OPENAI);
        when(anthropic.protocol()).thenReturn(LlmProtocol.ANTHROPIC);
        factory = new ChatModelFactory(mock(DefaultLlmModelDirectory.class), new LlmClientRegistry(List.of(openAi, anthropic)), 1, 0);
    }

    private static ResolvedChatModel resolved(LlmProtocol protocol, boolean reasoning) {
        return new ResolvedChatModel(1, 2, protocol, "https://example.test", "secret-key",
                Map.of("Authorization", "secret-header"), "chat", 4096, 512, 10, true, reasoning);
    }

    private static ChatRequest request(ToolChoice choice, long remainingMs) {
        return new ChatRequest("system", List.of(LlmMessage.user("question")),
                List.of(new ToolDefinition("tool", "description", Map.of())), BigDecimal.ONE, 128,
                choice, System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(remainingMs));
    }

    private static LlmResponse call(ChatModel bound, ToolChoice choice) {
        return bound.streamChat(request(choice, 30_000), LlmStreamHandler.NOOP, CancellationToken.none());
    }

    @Test
    void bindsCredentialsAndCapsTimeoutWithoutExposingSecrets() {
        var bound = factory.create(model, true, false);
        var request = request(ToolChoice.NONE, 2_900);
        var token = new CancellationToken();
        var response = new LlmResponse("answer", null, null, "stop", null);
        when(openAi.streamChat(any(), any(), any())).thenReturn(response);
        assertThat(bound.streamChat(request, LlmStreamHandler.NOOP, token)).isSameAs(response);
        var captured = ArgumentCaptor.forClass(LlmRequest.class);
        verify(openAi).streamChat(captured.capture(), same(LlmStreamHandler.NOOP), same(token));
        assertThat(captured.getValue()).isEqualTo(new LlmRequest(model.baseUrl(), model.apiKey(), model.extraHeaders(),
                model.modelCode(), request.systemPrompt(), request.messages(), request.tools(), request.temperature(),
                request.maxTokens(), 3, ToolChoice.NONE, true));
        assertThat(model.toString()).doesNotContain("secret");
        assertThat(captured.getValue().toString()).doesNotContain("secret");
        assertThat(new ResolvedEmbeddingModel(1, 2, model.baseUrl(), model.apiKey(), model.extraHeaders(),
                "embed", 128, 512, 10).toString()).doesNotContain("secret");
    }

    @Test
    void rejectionDisablesEffortOnlyForThisBindingAndDoesNotRetry() {
        var bound = factory.create(model, true, true);
        when(openAi.streamChat(any(), any(), any()))
                .thenThrow(new LlmApiException(422, false, "private prompt: unsupported reasoning_effort"))
                .thenThrow(new LlmApiException(400, false, "unsupported tool_choice"))
                .thenReturn(new LlmResponse("ok", null, null, "stop", null));
        assertThatThrownBy(() -> call(bound, ToolChoice.NONE))
                .isInstanceOfSatisfying(ModelException.class, ex -> {
                    assertThat(ex.kind()).isEqualTo(Kind.RETRY_WITH_DEFAULTS);
                    assertThat(ex.getMessage()).isEqualTo("对话模型请求失败（状态码 422）");
                    assertThat(ex.getCause()).isNull();
                });
        verify(openAi).streamChat(any(), any(), any());
        assertThatThrownBy(() -> call(bound, ToolChoice.NONE))
                .isInstanceOfSatisfying(ModelException.class, ex -> assertThat(ex.kind()).isEqualTo(Kind.UNSUPPORTED_TOOL_CHOICE));
        call(factory.create(model, true, false), ToolChoice.AUTO);
        var captured = ArgumentCaptor.forClass(LlmRequest.class);
        verify(openAi, times(3)).streamChat(captured.capture(), any(), any());
        assertThat(captured.getAllValues()).extracting(LlmRequest::lowReasoningEffort).containsExactly(true, false, true);
        assertThat(captured.getValue().timeoutSeconds()).isEqualTo(10);
    }

    @Test
    void hidesEchoedCredentialsFromNonKnowledgeRuns() {
        when(openAi.streamChat(any(), any(), any()))
                .thenThrow(new LlmApiException(403, false, "denied secret-key secret-header"));
        assertThatThrownBy(() -> call(factory.create(model, false, false), ToolChoice.AUTO))
                .isInstanceOf(ModelException.class).hasMessageNotContaining("secret");
    }

    @Test
    void headerRedactionCannotHideAnUnsupportedReasoningOptionFromTheBinding() throws Exception {
        try (var server = new MockWebServer()) {
            server.start();
            server.enqueue(new MockResponse().setResponseCode(422)
                    .setBody("{\"error\":{\"message\":\"unsupported reasoning_effort\"}}"));
            var client = new OpenAiCompatibleLlmClient(new OkHttpClient(), new ObjectMapper());
            var models = new ChatModelFactory(mock(DefaultLlmModelDirectory.class),
                    new LlmClientRegistry(List.of(client)), 1, 0);
            var configured = new ResolvedChatModel(1, 2, LlmProtocol.OPENAI, server.url("/").toString(),
                    "key", Map.of("X-Option", "effort"), "chat", 4096, 512, 10, true, true);

            assertThatThrownBy(() -> call(models.create(configured, true, false), ToolChoice.AUTO))
                    .isInstanceOfSatisfying(ModelException.class, error -> {
                        assertThat(error.getMessage()).doesNotContain("effort");
                        assertThat(error.kind()).isEqualTo(Kind.RETRY_WITH_DEFAULTS);
                    });
        }
    }

    @Test
    void lowEffortRequiresOpenAiAndReasoningSupport() {
        call(factory.create(resolved(LlmProtocol.ANTHROPIC, true), true, false), ToolChoice.AUTO);
        call(factory.create(resolved(LlmProtocol.OPENAI, false), true, false), ToolChoice.AUTO);
        verify(anthropic).streamChat(argThat(r -> !r.lowReasoningEffort()), any(), any());
        verify(openAi).streamChat(argThat(r -> !r.lowReasoningEffort()), any(), any());
    }

    @Test
    void bindingsShareEndpointCapacityAndReleaseOnFailure() {
        var first = factory.create(model, false, false);
        var second = factory.create(model, false, false);
        when(openAi.streamChat(any(), any(), any())).thenAnswer(invocation -> {
            assertThatThrownBy(() -> call(second, ToolChoice.AUTO))
                    .isInstanceOfSatisfying(ModelException.class, ex -> assertThat(ex.kind()).isEqualTo(Kind.FAILED))
                    .hasMessageContaining("队列已满");
            throw new LlmApiException(503, true, "busy");
        }).thenReturn(new LlmResponse("ok", null, null, "stop", null));
        assertThatThrownBy(() -> call(first, ToolChoice.AUTO))
                .isInstanceOfSatisfying(ModelException.class, ex -> assertThat(ex.kind()).isEqualTo(Kind.RETRYABLE))
                .hasMessage("busy");
        assertThat(call(second, ToolChoice.AUTO).text()).isEqualTo("ok");
    }
}
