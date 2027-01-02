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
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class AnthropicLlmClientTest {

    private MockWebServer server;
    private ObjectMapper objectMapper;
    private AnthropicLlmClient client;

    @BeforeEach
    void setUp() throws IOException {
        server = new MockWebServer();
        server.start();
        objectMapper = new ObjectMapper();
        client = new AnthropicLlmClient(new OkHttpClient(), objectMapper);
    }

    @AfterEach
    void tearDown() throws IOException {
        server.shutdown();
    }

    @Test
    void mergesConsecutiveToolResultsAndStreamsThinkingTextAndToolCalls() throws Exception {
        String sseBody = """
                event: message_start
                data: {"type":"message_start","message":{"usage":{"input_tokens":42,"output_tokens":0}}}

                event: content_block_start
                data: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":""}}

                event: content_block_delta
                data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"先查订单状态"}}

                event: content_block_start
                data: {"type":"content_block_start","index":1,"content_block":{"type":"text","text":""}}

                event: content_block_delta
                data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"正在为您查询"}}

                event: content_block_start
                data: {"type":"content_block_start","index":2,"content_block":{"type":"tool_use","id":"toolu_1","name":"query_order","input":{}}}

                event: content_block_delta
                data: {"type":"content_block_delta","index":2,"delta":{"type":"input_json_delta","partial_json":"{\\"id\\":"}}

                event: content_block_delta
                data: {"type":"content_block_delta","index":2,"delta":{"type":"input_json_delta","partial_json":"1001}"}}

                event: content_block_start
                data: {"type":"content_block_start","index":3,"content_block":{"type":"tool_use","id":"toolu_2","name":"get_server_time","input":{}}}

                event: message_delta
                data: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":31}}

                event: message_stop
                data: {"type":"message_stop"}

                """;

        server.enqueue(new MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "text/event-stream")
                .setBody(sseBody));

        List<LlmMessage> messages = List.of(
                LlmMessage.user("帮我查一下两个工具的结果"),
                LlmMessage.assistant("好的", null, List.of(
                        new ToolCall("toolu_prev_1", "tool_a", "{\"k\":1}"),
                        new ToolCall("toolu_prev_2", "tool_b", "{}")
                )),
                LlmMessage.toolResult("toolu_prev_1", "tool_a", "res-a", false),
                LlmMessage.toolResult("toolu_prev_2", "tool_b", "err-b", true)
        );

        LlmRequest request = new LlmRequest(
                server.url("/v1").toString(),
                "sk-ant-test-key",
                Map.of(),
                "claude-sonnet-4-5",
                "You are a helpful assistant.",
                messages,
                List.of(new ToolDefinition("query_order", "Query order", Map.of("type", "object"))),
                null,
                null,
                15
        );

        List<String> thinkingDeltas = new ArrayList<>();
        List<String> textDeltas = new ArrayList<>();
        CancellationToken token = new CancellationToken();
        LlmResponse response = client.streamChat(request, new LlmStreamHandler() {
            @Override
            public void onReasoningDelta(String delta) {
                thinkingDeltas.add(delta);
            }

            @Override
            public void onTextDelta(String delta) {
                textDeltas.add(delta);
            }
        }, token);
        assertThat(token.listenerCount()).isZero();

        RecordedRequest recorded = server.takeRequest(2, TimeUnit.SECONDS);
        assertThat(recorded).isNotNull();
        assertThat(recorded.getPath()).isEqualTo("/v1/messages");
        assertThat(recorded.getHeader("x-api-key")).isEqualTo("sk-ant-test-key");
        assertThat(recorded.getHeader("anthropic-version")).isEqualTo("2023-06-01");

        JsonNode sent = objectMapper.readTree(recorded.getBody().readUtf8());
        assertThat(sent.path("system").isArray()).isTrue();
        assertThat(sent.path("system").get(0).path("text").asString()).isEqualTo("You are a helpful assistant.");
        assertThat(sent.path("system").get(0).path("cache_control").path("type").asString()).isEqualTo("ephemeral");
        assertThat(sent.path("tools").get(0).path("cache_control").path("type").asString()).isEqualTo("ephemeral");
        assertThat(sent.path("max_tokens").asInt()).isEqualTo(4096);
        // 4 input LlmMessages -> 3 Anthropic messages because two consecutive TOOL results merge into 1 user message
        JsonNode sentMessages = sent.path("messages");
        assertThat(sentMessages).hasSize(3);
        assertThat(sentMessages.get(2).path("role").asString()).isEqualTo("user");
        JsonNode mergedToolBlocks = sentMessages.get(2).path("content");
        assertThat(mergedToolBlocks).hasSize(2);
        assertThat(mergedToolBlocks.get(0).path("type").asString()).isEqualTo("tool_result");
        assertThat(mergedToolBlocks.get(0).path("tool_use_id").asString()).isEqualTo("toolu_prev_1");
        assertThat(mergedToolBlocks.get(1).path("is_error").asBoolean()).isTrue();
        assertThat(mergedToolBlocks.get(1).path("cache_control").path("type").asString()).isEqualTo("ephemeral");

        assertThat(thinkingDeltas).containsExactly("先查订单状态");
        assertThat(textDeltas).containsExactly("正在为您查询");
        assertThat(response.reasoningContent()).isEqualTo("先查订单状态");
        assertThat(response.text()).isEqualTo("正在为您查询");
        assertThat(response.finishReason()).isEqualTo("tool_use");
        assertThat(response.tokenUsage()).isEqualTo(new TokenUsage(42, 31));
        assertThat(response.reportedUsage()).isEqualTo(new LlmResponse.ReportedUsage(42, 31, null, null));
        assertThat(response.toolCalls()).containsExactly(
                new ToolCall("toolu_1", "query_order", "{\"id\":1001}"),
                new ToolCall("toolu_2", "get_server_time", "{}")
        );
    }

    @Test
    void anthropicHttpErrorIsSanitizedAndRetryableOn429() {
        String key = "sk-ant-secret-8888";
        server.enqueue(new MockResponse()
                .setResponseCode(429)
                .setHeader("Content-Type", "application/json")
                .setBody("{\"error\":{\"type\":\"rate_limit_error\",\"message\":\"Quota exceeded for " + key + "\"}}"));

        LlmRequest request = new LlmRequest(
                server.url("/").toString(),
                key,
                Map.of(),
                "claude-sonnet-4-5",
                null,
                List.of(LlmMessage.user("Hi")),
                List.of(),
                null,
                16,
                10
        );

        assertThatThrownBy(() -> client.streamChat(request, LlmStreamHandler.NOOP, CancellationToken.none()))
                .isInstanceOf(LlmApiException.class)
                .satisfies(ex -> {
                    LlmApiException apiEx = (LlmApiException) ex;
                    assertThat(apiEx.statusCode()).isEqualTo(429);
                    assertThat(apiEx.retryable()).isTrue();
                    assertThat(apiEx.safeMessage()).doesNotContain(key);
                    assertThat(apiEx.safeMessage()).contains("[REDACTED]");
                });
    }

    @Test
    void streamClosedWithoutMessageStopOrStopReasonMarksIncomplete() {
        String truncatedSse = """
                event: message_start
                data: {"type":"message_start","message":{"usage":{"input_tokens":10,"output_tokens":0}}}

                event: content_block_delta
                data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"未完成内容"}}

                """;
        server.enqueue(new MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "text/event-stream")
                .setBody(truncatedSse));

        LlmRequest request = new LlmRequest(
                server.url("/").toString(),
                "sk-ant-test",
                Map.of(),
                "claude-sonnet-4-5",
                null,
                List.of(LlmMessage.user("Hi")),
                List.of(),
                null,
                64,
                10
        );

        LlmResponse response = client.streamChat(request, LlmStreamHandler.NOOP, CancellationToken.none());
        assertThat(response.text()).isEqualTo("未完成内容");
        assertThat(response.isIncompleteStream()).isTrue();
    }

    @Test
    void mergesTrailingUserReminderWithToolResultSetsToolChoiceNoneAndParsesCacheTokens() throws Exception {
        String sseBody = """
                event: message_start
                data: {"type":"message_start","message":{"usage":{"input_tokens":80,"cache_read_input_tokens":320,"cache_creation_input_tokens":40,"output_tokens":0}}}

                event: content_block_start
                data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":"已完成总结"}}

                event: message_delta
                data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":25}}

                event: message_stop
                data: {"type":"message_stop"}

                """;
        server.enqueue(new MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "text/event-stream")
                .setBody(sseBody));

        List<LlmMessage> messages = List.of(
                LlmMessage.user("查一下状态"),
                LlmMessage.assistant("", null, List.of(new ToolCall("toolu_1", "status", "{}"))),
                LlmMessage.toolResult("toolu_1", "status", "{\"ok\":true}", false),
                LlmMessage.user("【系统提示】禁止再调用工具，请直接总结")
        );

        LlmRequest request = new LlmRequest(
                server.url("/v1").toString(),
                "sk-ant-test",
                Map.of(),
                "claude-sonnet-4-5",
                "System",
                messages,
                List.of(new ToolDefinition("status", "Check status", Map.of("type", "object"))),
                null,
                null,
                15,
                ToolChoice.NONE,
                true
        );

        LlmResponse response = client.streamChat(request, LlmStreamHandler.NOOP, CancellationToken.none());
        RecordedRequest recorded = server.takeRequest(2, TimeUnit.SECONDS);
        assertThat(recorded).isNotNull();
        JsonNode sent = objectMapper.readTree(recorded.getBody().readUtf8());
        assertThat(sent.has("reasoning_effort")).isFalse();
        assertThat(sent.path("tool_choice").path("type").asString()).isEqualTo("none");
        // TOOL + trailing USER merged into single user message so roles alternate cleanly
        assertThat(sent.path("messages")).hasSize(3);
        JsonNode finalUserBlocks = sent.path("messages").get(2).path("content");
        assertThat(finalUserBlocks).hasSize(2);
        assertThat(finalUserBlocks.get(0).path("type").asString()).isEqualTo("tool_result");
        assertThat(finalUserBlocks.get(1).path("type").asString()).isEqualTo("text");
        assertThat(finalUserBlocks.get(1).path("text").asString()).contains("禁止再调用工具");

        assertThat(response.tokenUsage()).isEqualTo(new TokenUsage(440, 25, 320));
        assertThat(response.reportedUsage()).isEqualTo(new LlmResponse.ReportedUsage(80, 25, 320, 40));
    }
}
