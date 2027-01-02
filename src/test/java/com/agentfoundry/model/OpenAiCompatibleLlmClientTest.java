package com.agentfoundry.model;

import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.LlmResponse;
import com.agentfoundry.runtime.api.LlmStreamHandler;
import com.agentfoundry.runtime.api.TokenUsage;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.runtime.api.ToolChoice;
import com.agentfoundry.runtime.api.ToolDefinition;
import okhttp3.OkHttpClient;
import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import okhttp3.mockwebserver.RecordedRequest;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class OpenAiCompatibleLlmClientTest {

    private MockWebServer server;
    private ObjectMapper objectMapper;
    private OpenAiCompatibleLlmClient client;

    @BeforeEach
    void setUp() throws IOException {
        server = new MockWebServer();
        server.start();
        objectMapper = new ObjectMapper();
        client = new OpenAiCompatibleLlmClient(new OkHttpClient(), objectMapper);
    }

    @AfterEach
    void tearDown() throws IOException {
        server.shutdown();
    }

    @Test
    void streamChatNormalizesV1PathAndStreamsReasoningTextAndUsage() throws Exception {
        String sseBody = """
                data: {"choices":[{"index":0,"delta":{"reasoning_content":"先分析问题"}}]}

                data: {"choices":[{"index":0,"delta":{"content":"你好，"}}]}

                data: {"choices":[{"index":0,"delta":{"content":"世界！"},"finish_reason":"stop"}]}

                data: {"choices":[],"usage":{"prompt_tokens":18,"completion_tokens":9}}

                data: [DONE]

                """;
        server.enqueue(new MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "text/event-stream")
                .setBody(sseBody));

        String baseUrlWithV1 = server.url("/v1").toString();
        LlmRequest request = new LlmRequest(
                baseUrlWithV1,
                "sk-test-openai-key",
                Map.of("X-Custom-Trace", "trace-1"),
                "deepseek-reasoner",
                "You are concise.",
                List.of(LlmMessage.user("Hi")),
                List.of(),
                new BigDecimal("0.30"),
                128,
                15
        );

        List<String> reasoningChunks = new ArrayList<>();
        List<String> textChunks = new ArrayList<>();
        CancellationToken token = new CancellationToken();
        LlmResponse response = client.streamChat(request, new LlmStreamHandler() {
            @Override
            public void onReasoningDelta(String delta) {
                reasoningChunks.add(delta);
            }

            @Override
            public void onTextDelta(String delta) {
                textChunks.add(delta);
            }
        }, token);
        assertThat(token.listenerCount()).isZero();

        RecordedRequest recorded = server.takeRequest(2, TimeUnit.SECONDS);
        assertThat(recorded).isNotNull();
        assertThat(recorded.getPath()).isEqualTo("/v1/chat/completions");
        assertThat(recorded.getHeader("Authorization")).isEqualTo("Bearer sk-test-openai-key");
        assertThat(recorded.getHeader("X-Custom-Trace")).isEqualTo("trace-1");

        JsonNode sentBody = objectMapper.readTree(recorded.getBody().readUtf8());
        assertThat(sentBody.has("reasoning_effort")).isFalse();
        assertThat(sentBody.path("stream").asBoolean()).isTrue();
        assertThat(sentBody.path("stream_options").path("include_usage").asBoolean()).isTrue();
        assertThat(sentBody.path("messages").get(0).path("role").asString()).isEqualTo("system");
        assertThat(sentBody.path("messages").get(1).path("role").asString()).isEqualTo("user");

        assertThat(reasoningChunks).containsExactly("先分析问题");
        assertThat(textChunks).containsExactly("你好，", "世界！");
        assertThat(response.reasoningContent()).isEqualTo("先分析问题");
        assertThat(response.text()).isEqualTo("你好，世界！");
        assertThat(response.finishReason()).isEqualTo("stop");
        assertThat(response.tokenUsage()).isEqualTo(new TokenUsage(18, 9));
        assertThat(response.reportedUsage()).isEqualTo(new LlmResponse.ReportedUsage(18, 9, null, null));
    }

    @Test
    void streamChatAggregatesMultipleIncrementalToolCallsByIndex() throws Exception {
        String sseBody = """
                data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"get_weather","arguments":"{\\"city\\":"}}]}}]}

                data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":1,"id":"call_2","type":"function","function":{"name":"query_order","arguments":"{\\"orderId\\":"}}]}}]}

                data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\\"Shanghai\\"}"}}]}}]}

                data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":1,"function":{"arguments":"\\"ORD-99\\"}"}}]},"finish_reason":"tool_calls"}]}

                data: [DONE]

                """;
        server.enqueue(new MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "text/event-stream")
                .setBody(sseBody));

        LlmRequest request = new LlmRequest(
                server.url("/").toString(),
                "sk-tool-key",
                Map.of(),
                "gpt-4.1",
                null,
                List.of(LlmMessage.user("Check weather and order")),
                List.of(new ToolDefinition("get_weather", "Weather", Map.of("type", "object"))),
                null,
                null,
                15
        );

        LlmResponse response = client.streamChat(request, LlmStreamHandler.NOOP, CancellationToken.none());

        RecordedRequest recorded = server.takeRequest(2, TimeUnit.SECONDS);
        assertThat(recorded).isNotNull();
        assertThat(recorded.getPath()).isEqualTo("/v1/chat/completions");

        assertThat(response.finishReason()).isEqualTo("tool_calls");
        assertThat(response.toolCalls()).containsExactly(
                new ToolCall("call_1", "get_weather", "{\"city\":\"Shanghai\"}"),
                new ToolCall("call_2", "query_order", "{\"orderId\":\"ORD-99\"}")
        );
    }

    @Test
    void non2xxErrorScrubsApiKeyAndMarksRetryableStatus() {
        String secretKey = "sk-live-secret-9999";
        server.enqueue(new MockResponse()
                .setResponseCode(401)
                .setHeader("Content-Type", "application/json")
                .setBody("{\"error\":{\"message\":\"Incorrect API key provided: " + secretKey + "\"}}"));

        LlmRequest request = new LlmRequest(
                server.url("/").toString(),
                secretKey,
                Map.of("X-Version", "9"),
                "gpt-4.1",
                null,
                List.of(LlmMessage.user("Hi")),
                List.of(),
                null,
                16,
                10
        );

        assertThat(request.toString()).doesNotContain(secretKey);

        assertThatThrownBy(() -> client.streamChat(request, LlmStreamHandler.NOOP, CancellationToken.none()))
                .isInstanceOf(LlmApiException.class)
                .satisfies(ex -> {
                    LlmApiException apiEx = (LlmApiException) ex;
                    assertThat(apiEx.statusCode()).isEqualTo(401);
                    assertThat(apiEx.retryable()).isFalse();
                    assertThat(apiEx.safeMessage()).doesNotContain(secretKey, "sk-live-secret");
                    assertThat(apiEx.safeMessage()).contains("[REDACTED]");
                });

        server.enqueue(new MockResponse()
                .setResponseCode(429)
                .setHeader("Content-Type", "application/json")
                .setBody("{\"error\":{\"message\":\"Rate limit exceeded\"}}"));

        assertThatThrownBy(() -> client.streamChat(request, LlmStreamHandler.NOOP, CancellationToken.none()))
                .isInstanceOf(LlmApiException.class)
                .satisfies(ex -> {
                    LlmApiException apiEx = (LlmApiException) ex;
                    assertThat(apiEx.statusCode()).isEqualTo(429);
                    assertThat(apiEx.retryable()).isTrue();
                });
    }

    @Test
    void cancellationTokenStopsActiveStream() {
        String slowBody = """
                data: {"choices":[{"index":0,"delta":{"content":"part1"}}]}

                data: {"choices":[{"index":0,"delta":{"content":"part2"}}]}

                data: [DONE]

                """;
        server.enqueue(new MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "text/event-stream")
                .throttleBody(40, 200, TimeUnit.MILLISECONDS)
                .setBody(slowBody));

        CancellationToken token = new CancellationToken();
        LlmRequest request = new LlmRequest(
                server.url("/").toString(),
                "sk-cancel-test",
                Map.of(),
                "gpt-4.1",
                null,
                List.of(LlmMessage.user("Long answer")),
                List.of(),
                null,
                64,
                10
        );

        assertThatThrownBy(() -> client.streamChat(request, new LlmStreamHandler() {
            @Override
            public void onTextDelta(String delta) {
                token.cancel();
            }
        }, token))
                .isInstanceOf(LlmApiException.class)
                .satisfies(ex -> assertThat(((LlmApiException) ex).safeMessage()).contains("取消"));
    }

    @Test
    void streamClosedWithoutDoneOrFinishReasonMarksIncomplete() {
        String truncatedSse = """
                data: {"choices":[{"index":0,"delta":{"content":"半截内容"}}]}

                """;
        server.enqueue(new MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "text/event-stream")
                .setBody(truncatedSse));

        LlmRequest request = new LlmRequest(
                server.url("/").toString(),
                "sk-test",
                Map.of(),
                "gpt-4.1",
                null,
                List.of(LlmMessage.user("Hi")),
                List.of(),
                null,
                64,
                10
        );

        LlmResponse response = client.streamChat(request, LlmStreamHandler.NOOP, CancellationToken.none());
        assertThat(response.text()).isEqualTo("半截内容");
        assertThat(response.isIncompleteStream()).isTrue();
        assertThat(response.reportedUsage()).isEqualTo(new LlmResponse.ReportedUsage(null, null, null, null));
    }

    @Test
    void cacheZeroIsObservedAndNormalizationDoesNotEraseProviderCounts() {
        var usage = new StreamUsage();
        usage.openAi(objectMapper.readTree("{\"prompt_tokens\":5,\"prompt_cache_hit_tokens\":0}"));
        assertThat(usage.reported()).isEqualTo(new LlmResponse.ReportedUsage(5, null, 0, null));
        usage.openAi(objectMapper.readTree("{\"completion_tokens\":0,\"prompt_cache_hit_tokens\":8}"));
        assertThat(usage.reported()).isEqualTo(new LlmResponse.ReportedUsage(5, 0, 8, null));
        assertThat(usage.normalized()).isEqualTo(new TokenUsage(5, 0, 5));
    }

    @Test
    void sendsToolChoiceNoneAndParsesCachedPromptTokens() throws Exception {
        String sseBody = """
                data: {"choices":[{"index":0,"delta":{"content":"汇总完成"},"finish_reason":"stop"}]}

                data: {"choices":[],"usage":{"prompt_tokens":500,"completion_tokens":20,"prompt_tokens_details":{"cached_tokens":420}}}

                data: [DONE]

                """;
        server.enqueue(new MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "text/event-stream")
                .setBody(sseBody));

        LlmRequest request = new LlmRequest(
                server.url("/v1").toString(),
                "sk-test-key",
                Map.of(),
                "glm-5.4",
                "System",
                List.of(LlmMessage.user("Summarize")),
                List.of(new ToolDefinition("get_order", "Query order", Map.of("type", "object"))),
                null,
                null,
                15,
                ToolChoice.NONE,
                true
        );

        LlmResponse response = client.streamChat(request, LlmStreamHandler.NOOP, CancellationToken.none());

        RecordedRequest recorded = server.takeRequest(2, TimeUnit.SECONDS);
        assertThat(recorded).isNotNull();
        JsonNode sentBody = objectMapper.readTree(recorded.getBody().readUtf8());
        assertThat(sentBody.path("reasoning_effort").asString()).isEqualTo("low");
        assertThat(sentBody.path("tools")).hasSize(1);
        assertThat(sentBody.path("tool_choice").asString()).isEqualTo("none");
        assertThat(response.tokenUsage()).isEqualTo(new TokenUsage(500, 20, 420));
        assertThat(response.reportedUsage()).isEqualTo(new LlmResponse.ReportedUsage(500, 20, 420, null));
    }
}
