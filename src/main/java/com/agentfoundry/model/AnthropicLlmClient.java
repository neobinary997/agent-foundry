package com.agentfoundry.model;

import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.LlmResponse;
import com.agentfoundry.runtime.api.LlmRole;
import com.agentfoundry.runtime.api.LlmStreamHandler;
import com.agentfoundry.runtime.api.TokenUsage;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.runtime.api.ToolChoice;
import com.agentfoundry.runtime.api.ToolDefinition;
import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.RequestBody;
import okhttp3.Response;
import okhttp3.sse.EventSource;
import okhttp3.sse.EventSourceListener;
import okhttp3.sse.EventSources;
import org.springframework.stereotype.Component;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.node.ArrayNode;
import tools.jackson.databind.node.ObjectNode;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

@Component
public class AnthropicLlmClient implements LlmClient {

    private static final MediaType JSON_MEDIA_TYPE = MediaType.get("application/json; charset=utf-8");
    private static final String ANTHROPIC_VERSION = "2023-06-01";
    private static final int DEFAULT_MAX_TOKENS = 4096;

    private final OkHttpClient baseClient;
    private final ObjectMapper objectMapper;

    public AnthropicLlmClient(OkHttpClient baseClient, ObjectMapper objectMapper) {
        this.baseClient = baseClient;
        this.objectMapper = objectMapper;
    }

    @Override
    public LlmProtocol protocol() {
        return LlmProtocol.ANTHROPIC;
    }

    @Override
    public LlmResponse streamChat(
            LlmRequest request,
            LlmStreamHandler handler,
            CancellationToken cancellationToken
    ) {
        LlmStreamHandler effectiveHandler = handler != null ? handler : LlmStreamHandler.NOOP;
        CancellationToken token = cancellationToken != null ? cancellationToken : CancellationToken.none();
        if (token.isCancelled()) {
            throw new LlmApiException(0, false, "请求已取消");
        }

        String url = LlmUrlUtils.buildAnthropicMessagesUrl(request.baseUrl());
        String payloadJson = objectMapper.writeValueAsString(buildPayload(request));

        Request.Builder reqBuilder = new Request.Builder()
                .url(url)
                .post(RequestBody.create(payloadJson, JSON_MEDIA_TYPE));
        for (Map.Entry<String, String> entry : request.extraHeaders().entrySet()) {
            if (entry.getKey() != null && !entry.getKey().isBlank() && entry.getValue() != null) {
                reqBuilder.header(entry.getKey().trim(), entry.getValue());
            }
        }
        reqBuilder.header("x-api-key", request.apiKey());
        reqBuilder.header("anthropic-version", ANTHROPIC_VERSION);
        reqBuilder.header("Accept", "text/event-stream");

        OkHttpClient scopedClient = baseClient.newBuilder()
                .readTimeout(request.timeoutSeconds(), TimeUnit.SECONDS)
                .build();

        CompletableFuture<LlmResponse> future = new CompletableFuture<>();
        StreamState state = new StreamState();

        EventSource eventSource = EventSources.createFactory(scopedClient).newEventSource(
                reqBuilder.build(),
                new EventSourceListener() {
                    @Override
                    public void onEvent(EventSource es, String id, String type, String data) {
                        if (future.isDone() || data == null || data.isBlank()) {
                            return;
                        }
                        try {
                            JsonNode root = objectMapper.readTree(data.trim());
                            String eventType = (type != null && !type.isBlank())
                                    ? type
                                    : root.path("type").asString("");
                            if ("error".equals(eventType)) {
                                String rawMsg = root.path("error").path("message").asString("Anthropic 流式响应错误");
                                future.completeExceptionally(new LlmApiException(
                                        500,
                                        false,
                                        LlmApiException.sanitize(rawMsg, request.apiKey(), request.extraHeaders())
                                ));
                                es.cancel();
                                return;
                            }
                            if ("message_stop".equals(eventType)) {
                                future.complete(state.toResponse(true));
                                es.cancel();
                                return;
                            }
                            parseEvent(eventType, root, state, effectiveHandler);
                        } catch (RuntimeException ex) {
                            future.completeExceptionally(new LlmApiException(
                                    0,
                                    false,
                                    LlmApiException.sanitize("解析 Anthropic SSE 分片失败: " + ex.getMessage(), request.apiKey(), request.extraHeaders()),
                                    ex
                            ));
                            es.cancel();
                        }
                    }

                    @Override
                    public void onClosed(EventSource es) {
                        if (!future.isDone()) {
                            boolean hasFinishReason = state.finishReason != null && !state.finishReason.isBlank();
                            future.complete(state.toResponse(hasFinishReason));
                        }
                    }

                    @Override
                    public void onFailure(EventSource es, Throwable t, Response response) {
                        if (future.isDone()) {
                            return;
                        }
                        future.completeExceptionally(SseErrorHelper.toApiException(
                                t, response, request, token, objectMapper
                        ));
                    }
                }
        );

        Runnable cancelAction = () -> {
            eventSource.cancel();
            future.completeExceptionally(new LlmApiException(0, false, "请求已取消"));
        };
        token.onCancel(cancelAction);

        try {
            return SseErrorHelper.awaitResponse(future, request.timeoutSeconds(), token, eventSource::cancel);
        } finally {
            token.removeOnCancel(cancelAction);
        }
    }

    private ObjectNode buildPayload(LlmRequest request) {
        ObjectNode root = objectMapper.createObjectNode();
        root.put("model", request.modelCode());
        root.put("stream", true);
        root.put("max_tokens", request.maxTokens() != null ? request.maxTokens() : DEFAULT_MAX_TOKENS);

        if (request.systemPrompt() != null && !request.systemPrompt().isBlank()) {
            ArrayNode systemBlocks = root.putArray("system");
            ObjectNode sysBlock = systemBlocks.addObject();
            sysBlock.put("type", "text");
            sysBlock.put("text", request.systemPrompt());
            markEphemeralCache(sysBlock);
        }
        if (request.temperature() != null) {
            root.put("temperature", request.temperature());
        }

        ArrayNode messagesNode = root.putArray("messages");
        List<LlmMessage> messages = request.messages();
        int i = 0;
        while (i < messages.size()) {
            LlmMessage msg = messages.get(i);
            if (msg.role() == LlmRole.TOOL) {
                // Anthropic requires consecutive tool_result blocks (and any immediately following user prompt)
                // to be merged into a single user message so roles strictly alternate user/assistant.
                ObjectNode userMsg = messagesNode.addObject();
                userMsg.put("role", "user");
                ArrayNode contentBlocks = userMsg.putArray("content");
                while (i < messages.size() && messages.get(i).role() == LlmRole.TOOL) {
                    LlmMessage toolMsg = messages.get(i);
                    ObjectNode block = contentBlocks.addObject();
                    block.put("type", "tool_result");
                    block.put("tool_use_id", toolMsg.toolCallId());
                    block.put("content", toolMsg.content() != null ? toolMsg.content() : "");
                    if (toolMsg.isToolError()) {
                        block.put("is_error", true);
                    }
                    i++;
                }
                while (i < messages.size() && messages.get(i).role() == LlmRole.USER) {
                    String text = messages.get(i).content();
                    if (text != null && !text.isEmpty()) {
                        ObjectNode textBlock = contentBlocks.addObject();
                        textBlock.put("type", "text");
                        textBlock.put("text", text);
                    }
                    i++;
                }
                continue;
            }
            if (msg.role() == LlmRole.USER) {
                ObjectNode userMsg = messagesNode.addObject();
                userMsg.put("role", "user");
                StringBuilder combined = new StringBuilder(msg.content() != null ? msg.content() : "");
                i++;
                while (i < messages.size() && messages.get(i).role() == LlmRole.USER) {
                    String nextText = messages.get(i).content();
                    if (nextText != null && !nextText.isEmpty()) {
                        if (!combined.isEmpty()) {
                            combined.append("\n\n");
                        }
                        combined.append(nextText);
                    }
                    i++;
                }
                userMsg.put("content", combined.toString());
                continue;
            } else if (msg.role() == LlmRole.ASSISTANT) {
                ObjectNode assistantMsg = messagesNode.addObject();
                assistantMsg.put("role", "assistant");
                if (msg.toolCalls().isEmpty()) {
                    assistantMsg.put("content", msg.content() != null ? msg.content() : "");
                } else {
                    ArrayNode contentBlocks = assistantMsg.putArray("content");
                    if (msg.content() != null && !msg.content().isEmpty()) {
                        ObjectNode textBlock = contentBlocks.addObject();
                        textBlock.put("type", "text");
                        textBlock.put("text", msg.content());
                    }
                    for (ToolCall tc : msg.toolCalls()) {
                        ObjectNode toolUse = contentBlocks.addObject();
                        toolUse.put("type", "tool_use");
                        toolUse.put("id", tc.id());
                        toolUse.put("name", tc.name());
                        toolUse.set("input", parseToolInput(tc.argumentsJson()));
                    }
                }
            }
            i++;
        }

        if (messagesNode.size() >= 2) {
            markLastMessageEphemeralCache(messagesNode.get(messagesNode.size() - 1));
        }

        if (!request.tools().isEmpty()) {
            ArrayNode toolsNode = root.putArray("tools");
            ObjectNode lastToolNode = null;
            for (ToolDefinition tool : request.tools()) {
                ObjectNode toolNode = toolsNode.addObject();
                toolNode.put("name", tool.name());
                if (tool.description() != null) {
                    toolNode.put("description", tool.description());
                }
                if (tool.parametersSchema() != null) {
                    toolNode.set("input_schema", objectMapper.valueToTree(tool.parametersSchema()));
                } else {
                    ObjectNode emptySchema = toolNode.putObject("input_schema");
                    emptySchema.put("type", "object");
                    emptySchema.putObject("properties");
                }
                lastToolNode = toolNode;
            }
            if (lastToolNode != null) {
                markEphemeralCache(lastToolNode);
            }
            if (request.toolChoice() == ToolChoice.NONE) {
                root.putObject("tool_choice").put("type", "none");
            }
        }
        return root;
    }

    private void markEphemeralCache(ObjectNode node) {
        node.putObject("cache_control").put("type", "ephemeral");
    }

    private void markLastMessageEphemeralCache(JsonNode messageNode) {
        if (!(messageNode instanceof ObjectNode obj)) {
            return;
        }
        JsonNode content = obj.get("content");
        if (content != null && content.isArray() && !content.isEmpty()) {
            JsonNode lastBlock = content.get(content.size() - 1);
            if (lastBlock instanceof ObjectNode blockObj) {
                markEphemeralCache(blockObj);
            }
        } else if (content != null && content.isString()) {
            String text = content.asString();
            ArrayNode blocks = obj.putArray("content");
            ObjectNode textBlock = blocks.addObject();
            textBlock.put("type", "text");
            textBlock.put("text", text);
            markEphemeralCache(textBlock);
        }
    }

    private JsonNode parseToolInput(String argumentsJson) {
        if (argumentsJson == null || argumentsJson.isBlank()) {
            return objectMapper.createObjectNode();
        }
        try {
            JsonNode parsed = objectMapper.readTree(argumentsJson);
            return parsed.isObject() ? parsed : objectMapper.createObjectNode();
        } catch (RuntimeException ignored) {
            return objectMapper.createObjectNode();
        }
    }

    private void parseEvent(String eventType, JsonNode root, StreamState state, LlmStreamHandler handler) {
        switch (eventType) {
            case "message_start" -> {
                JsonNode usage = root.path("message").path("usage");
                if (usage.isObject()) {
                    state.promptTokens = usage.path("input_tokens").asInt(state.promptTokens);
                    state.completionTokens = usage.path("output_tokens").asInt(state.completionTokens);
                    state.cacheReadInputTokens = usage.path("cache_read_input_tokens").asInt(state.cacheReadInputTokens);
                    state.cacheCreationInputTokens = usage.path("cache_creation_input_tokens").asInt(state.cacheCreationInputTokens);
                }
            }
            case "content_block_start" -> {
                int index = root.path("index").asInt(0);
                JsonNode block = root.path("content_block");
                String blockType = block.path("type").asString("");
                if ("tool_use".equals(blockType)) {
                    ToolCallAccumulator acc = new ToolCallAccumulator(
                            block.path("id").asString(""),
                            block.path("name").asString("")
                    );
                    // Anthropic emits "input": {} in content_block_start even when input_json_delta follows.
                    // Only capture non-empty inline input as fallback; never prepend "{}" before partial_json deltas.
                    JsonNode initialInput = block.path("input");
                    if (initialInput.isObject() && !initialInput.isEmpty()) {
                        acc.initialFallbackInput = objectMapper.writeValueAsString(initialInput);
                    }
                    state.toolCalls.put(index, acc);
                } else if ("text".equals(blockType) && block.path("text").isString()) {
                    String text = block.path("text").asString();
                    if (!text.isEmpty()) {
                        state.text.append(text);
                        handler.onTextDelta(text);
                    }
                } else if ("thinking".equals(blockType) && block.path("thinking").isString()) {
                    String thinking = block.path("thinking").asString();
                    if (!thinking.isEmpty()) {
                        state.reasoning.append(thinking);
                        handler.onReasoningDelta(thinking);
                    }
                }
            }
            case "content_block_delta" -> {
                int index = root.path("index").asInt(0);
                JsonNode delta = root.path("delta");
                String deltaType = delta.path("type").asString("");
                if ("text_delta".equals(deltaType) && delta.path("text").isString()) {
                    String text = delta.path("text").asString();
                    if (!text.isEmpty()) {
                        state.text.append(text);
                        handler.onTextDelta(text);
                    }
                } else if ("thinking_delta".equals(deltaType) && delta.path("thinking").isString()) {
                    String thinking = delta.path("thinking").asString();
                    if (!thinking.isEmpty()) {
                        state.reasoning.append(thinking);
                        handler.onReasoningDelta(thinking);
                    }
                } else if ("input_json_delta".equals(deltaType) && delta.path("partial_json").isString()) {
                    ToolCallAccumulator acc = state.toolCalls.get(index);
                    if (acc != null) {
                        acc.arguments.append(delta.path("partial_json").asString());
                    }
                }
            }
            case "message_delta" -> {
                JsonNode delta = root.path("delta");
                if (delta.hasNonNull("stop_reason") && delta.path("stop_reason").isString()) {
                    state.finishReason = delta.path("stop_reason").asString();
                }
                JsonNode usage = root.path("usage");
                if (usage.isObject()) {
                    if (usage.hasNonNull("output_tokens")) {
                        state.completionTokens = usage.path("output_tokens").asInt(state.completionTokens);
                    }
                    if (usage.hasNonNull("input_tokens")) {
                        state.promptTokens = usage.path("input_tokens").asInt(state.promptTokens);
                    }
                    if (usage.hasNonNull("cache_read_input_tokens")) {
                        state.cacheReadInputTokens = usage.path("cache_read_input_tokens").asInt(state.cacheReadInputTokens);
                    }
                    if (usage.hasNonNull("cache_creation_input_tokens")) {
                        state.cacheCreationInputTokens = usage.path("cache_creation_input_tokens").asInt(state.cacheCreationInputTokens);
                    }
                }
            }
            default -> {
                // Ignore ping / content_block_stop and other non-content SSE events
            }
        }
    }

    private static final class StreamState {
        final StringBuilder text = new StringBuilder();
        final StringBuilder reasoning = new StringBuilder();
        final Map<Integer, ToolCallAccumulator> toolCalls = new TreeMap<>();
        String finishReason;
        int promptTokens;
        int completionTokens;
        int cacheReadInputTokens;
        int cacheCreationInputTokens;

        LlmResponse toResponse(boolean streamCompleted) {
            List<ToolCall> calls = new ArrayList<>(toolCalls.size());
            for (ToolCallAccumulator acc : toolCalls.values()) {
                String deltaArgs = acc.arguments.toString();
                String finalArgs;
                if (!deltaArgs.isBlank()) {
                    finalArgs = deltaArgs;
                } else if (acc.initialFallbackInput != null && !acc.initialFallbackInput.isBlank()) {
                    finalArgs = acc.initialFallbackInput;
                } else {
                    finalArgs = "{}";
                }
                calls.add(new ToolCall(acc.id, acc.name, finalArgs));
            }
            int totalPromptTokens = promptTokens + cacheReadInputTokens + cacheCreationInputTokens;
            return new LlmResponse(
                    text.toString(),
                    reasoning.toString(),
                    calls,
                    finishReason,
                    new TokenUsage(totalPromptTokens, completionTokens, cacheReadInputTokens),
                    streamCompleted
            );
        }
    }

    private static final class ToolCallAccumulator {
        final String id;
        final String name;
        final StringBuilder arguments = new StringBuilder();
        String initialFallbackInput;

        ToolCallAccumulator(String id, String name) {
            this.id = id;
            this.name = name;
        }
    }
}
