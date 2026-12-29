package com.agentfoundry.model;

import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.LlmResponse;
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
public class OpenAiCompatibleLlmClient implements LlmClient {

    private static final MediaType JSON_MEDIA_TYPE = MediaType.get("application/json; charset=utf-8");

    private final OkHttpClient baseClient;
    private final ObjectMapper objectMapper;

    public OpenAiCompatibleLlmClient(OkHttpClient baseClient, ObjectMapper objectMapper) {
        this.baseClient = baseClient;
        this.objectMapper = objectMapper;
    }

    @Override
    public LlmProtocol protocol() {
        return LlmProtocol.OPENAI;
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

        String url = LlmUrlUtils.buildOpenAiChatUrl(request.baseUrl());
        String payloadJson = objectMapper.writeValueAsString(buildPayload(request));

        Request.Builder reqBuilder = new Request.Builder()
                .url(url)
                .post(RequestBody.create(payloadJson, JSON_MEDIA_TYPE));
        for (Map.Entry<String, String> entry : request.extraHeaders().entrySet()) {
            if (entry.getKey() != null && !entry.getKey().isBlank() && entry.getValue() != null) {
                reqBuilder.header(entry.getKey().trim(), entry.getValue());
            }
        }
        reqBuilder.header("Authorization", "Bearer " + request.apiKey());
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
                        String trimmed = data.trim();
                        if ("[DONE]".equals(trimmed)) {
                            future.complete(state.toResponse(true));
                            es.cancel();
                            return;
                        }
                        try {
                            JsonNode root = objectMapper.readTree(trimmed);
                            parseChunk(root, state, effectiveHandler);
                        } catch (RuntimeException ex) {
                            future.completeExceptionally(new LlmApiException(
                                    0,
                                    false,
                                    LlmApiException.sanitize("解析 OpenAI SSE 分片失败: " + ex.getMessage(), request.apiKey(), request.extraHeaders()),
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
        if (request.lowReasoningEffort()) {
            root.put("reasoning_effort", "low");
        }
        ObjectNode streamOptions = root.putObject("stream_options");
        streamOptions.put("include_usage", true);

        if (request.temperature() != null) {
            root.put("temperature", request.temperature());
        }
        if (request.maxTokens() != null) {
            root.put("max_tokens", request.maxTokens());
        }

        ArrayNode messagesNode = root.putArray("messages");
        if (request.systemPrompt() != null && !request.systemPrompt().isBlank()) {
            ObjectNode sys = messagesNode.addObject();
            sys.put("role", "system");
            sys.put("content", request.systemPrompt());
        }

        for (LlmMessage msg : request.messages()) {
            switch (msg.role()) {
                case USER -> {
                    ObjectNode node = messagesNode.addObject();
                    node.put("role", "user");
                    node.put("content", msg.content() != null ? msg.content() : "");
                }
                case ASSISTANT -> {
                    ObjectNode node = messagesNode.addObject();
                    node.put("role", "assistant");
                    if (msg.content() != null && !msg.content().isEmpty()) {
                        node.put("content", msg.content());
                    } else if (msg.toolCalls().isEmpty()) {
                        node.put("content", "");
                    }
                    if (!msg.toolCalls().isEmpty()) {
                        ArrayNode toolCallsNode = node.putArray("tool_calls");
                        for (ToolCall tc : msg.toolCalls()) {
                            ObjectNode tcNode = toolCallsNode.addObject();
                            tcNode.put("id", tc.id());
                            tcNode.put("type", "function");
                            ObjectNode fnNode = tcNode.putObject("function");
                            fnNode.put("name", tc.name());
                            fnNode.put("arguments", tc.argumentsJson() != null ? tc.argumentsJson() : "{}");
                        }
                    }
                }
                case TOOL -> {
                    ObjectNode node = messagesNode.addObject();
                    node.put("role", "tool");
                    node.put("tool_call_id", msg.toolCallId());
                    node.put("content", msg.content() != null ? msg.content() : "");
                }
            }
        }

        if (!request.tools().isEmpty()) {
            ArrayNode toolsNode = root.putArray("tools");
            for (ToolDefinition tool : request.tools()) {
                ObjectNode toolNode = toolsNode.addObject();
                toolNode.put("type", "function");
                ObjectNode fnNode = toolNode.putObject("function");
                fnNode.put("name", tool.name());
                if (tool.description() != null) {
                    fnNode.put("description", tool.description());
                }
                if (tool.parametersSchema() != null) {
                    fnNode.set("parameters", objectMapper.valueToTree(tool.parametersSchema()));
                } else {
                    ObjectNode emptyParams = fnNode.putObject("parameters");
                    emptyParams.put("type", "object");
                    emptyParams.putObject("properties");
                }
            }
            if (request.toolChoice() == ToolChoice.NONE) {
                root.put("tool_choice", "none");
            }
        }
        return root;
    }

    private void parseChunk(JsonNode root, StreamState state, LlmStreamHandler handler) {
        JsonNode usage = root.path("usage");
        if (usage.isObject()) {
            if (usage.hasNonNull("prompt_tokens")) {
                state.promptTokens = usage.path("prompt_tokens").asInt(state.promptTokens);
            }
            if (usage.hasNonNull("completion_tokens")) {
                state.completionTokens = usage.path("completion_tokens").asInt(state.completionTokens);
            }
            JsonNode promptDetails = usage.path("prompt_tokens_details");
            if (promptDetails.isObject() && promptDetails.hasNonNull("cached_tokens")) {
                state.cachedPromptTokens = promptDetails.path("cached_tokens").asInt(state.cachedPromptTokens);
            } else if (usage.hasNonNull("prompt_cache_hit_tokens")) {
                state.cachedPromptTokens = usage.path("prompt_cache_hit_tokens").asInt(state.cachedPromptTokens);
            }
        }

        JsonNode choices = root.path("choices");
        if (!choices.isArray() || choices.isEmpty()) {
            return;
        }
        JsonNode choice = choices.get(0);
        if (choice.hasNonNull("finish_reason") && choice.path("finish_reason").isString()) {
            state.finishReason = choice.path("finish_reason").asString();
        }

        JsonNode delta = choice.path("delta");
        if (!delta.isObject()) {
            return;
        }

        JsonNode reasoningNode = delta.path("reasoning_content");
        if (reasoningNode.isString()) {
            String reasoning = reasoningNode.asString();
            if (!reasoning.isEmpty()) {
                state.reasoning.append(reasoning);
                handler.onReasoningDelta(reasoning);
            }
        }

        JsonNode contentNode = delta.path("content");
        if (contentNode.isString()) {
            String content = contentNode.asString();
            if (!content.isEmpty()) {
                state.text.append(content);
                handler.onTextDelta(content);
            }
        }

        JsonNode toolCallsNode = delta.path("tool_calls");
        if (toolCallsNode.isArray()) {
            for (JsonNode tcDelta : toolCallsNode) {
                int index = tcDelta.path("index").asInt(0);
                ToolCallAccumulator acc = state.toolCalls.computeIfAbsent(index, ignored -> new ToolCallAccumulator());
                if (tcDelta.path("id").isString() && !tcDelta.path("id").asString().isEmpty()) {
                    acc.id = tcDelta.path("id").asString();
                }
                JsonNode fnNode = tcDelta.path("function");
                if (fnNode.isObject()) {
                    if (fnNode.path("name").isString() && !fnNode.path("name").asString().isEmpty()) {
                        acc.name.append(fnNode.path("name").asString());
                    }
                    if (fnNode.path("arguments").isString()) {
                        acc.arguments.append(fnNode.path("arguments").asString());
                    }
                }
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
        int cachedPromptTokens;

        LlmResponse toResponse(boolean streamCompleted) {
            List<ToolCall> calls = new ArrayList<>(toolCalls.size());
            for (ToolCallAccumulator acc : toolCalls.values()) {
                String args = acc.arguments.toString();
                calls.add(new ToolCall(
                        acc.id != null ? acc.id : "",
                        acc.name.toString(),
                        args.isBlank() ? "{}" : args
                ));
            }
            return new LlmResponse(
                    text.toString(),
                    reasoning.toString(),
                    calls,
                    finishReason,
                    new TokenUsage(promptTokens, completionTokens, cachedPromptTokens),
                    streamCompleted
            );
        }
    }

    private static final class ToolCallAccumulator {
        String id;
        final StringBuilder name = new StringBuilder();
        final StringBuilder arguments = new StringBuilder();
    }
}
