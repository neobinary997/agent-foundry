package com.agentfoundry.runtime;

import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.gateway.LlmApiException;
import com.agentfoundry.gateway.LlmClient;
import com.agentfoundry.gateway.LlmClientRegistry;
import com.agentfoundry.gateway.LlmMessage;
import com.agentfoundry.gateway.LlmProtocol;
import com.agentfoundry.gateway.LlmRequest;
import com.agentfoundry.gateway.LlmResponse;
import com.agentfoundry.gateway.LlmStreamHandler;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.ToolRegistry;
import com.agentfoundry.mcp.ToolResultTruncator;
import com.agentfoundry.persistence.entity.AgentEntity;
import com.agentfoundry.persistence.entity.ChatMessageEntity;
import com.agentfoundry.persistence.entity.LlmModelEntity;
import com.agentfoundry.persistence.entity.LlmProviderEntity;
import com.agentfoundry.persistence.mapper.AgentRunMapper;
import com.agentfoundry.persistence.mapper.ChatMessageMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.DisposableBean;
import org.springframework.stereotype.Component;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

@Component
public class NativeAgentExecutor implements AgentExecutor, DisposableBean {

    private static final Logger log = LoggerFactory.getLogger(NativeAgentExecutor.class);
    private static final int MAX_PRE_STREAM_RETRIES = 2;
    private static final long[] RETRY_BACKOFF_MS = {500L, 1500L};
    private static final int TOOL_PREVIEW_MAX_CHARS = 400;

    private final LlmClientRegistry llmClientRegistry;
    private final McpToolRouter mcpToolRouter;
    private final CryptoService cryptoService;
    private final ChatMessageMapper chatMessageMapper;
    private final AgentRunMapper agentRunMapper;
    private final ObjectMapper objectMapper;
    private final KnowledgeContext knowledge;
    private final ScheduledExecutorService timeoutScheduler;

    public NativeAgentExecutor(
            LlmClientRegistry llmClientRegistry,
            McpToolRouter mcpToolRouter,
            CryptoService cryptoService,
            ChatMessageMapper chatMessageMapper,
            AgentRunMapper agentRunMapper,
            ObjectMapper objectMapper,
            KnowledgeContext knowledge
    ) {
        this.llmClientRegistry = llmClientRegistry;
        this.mcpToolRouter = mcpToolRouter;
        this.cryptoService = cryptoService;
        this.chatMessageMapper = chatMessageMapper;
        this.agentRunMapper = agentRunMapper;
        this.objectMapper = objectMapper;
        this.knowledge = knowledge;
        this.timeoutScheduler = Executors.newSingleThreadScheduledExecutor(r -> {
            Thread t = new Thread(r, "agent-run-timeout");
            t.setDaemon(true);
            return t;
        });
    }

    @Override
    public AgentRuntimeType runtimeType() {
        return AgentRuntimeType.NATIVE;
    }

    @Override
    public AgentRunResult execute(
            AgentExecutionContext context,
            AgentEventListener listener,
            CancellationToken cancellationToken
    ) {
        AgentEventListener effectiveListener = listener != null ? listener : AgentEventListener.NOOP;
        CancellationToken token = cancellationToken != null ? cancellationToken : CancellationToken.none();

        long startNanos = System.nanoTime();
        AgentEntity agent = context.agent();
        LlmModelEntity model = context.model();
        LlmProviderEntity provider = context.provider();

        int maxSteps = agent.getMaxSteps() != null && agent.getMaxSteps() > 0 ? agent.getMaxSteps() : 10;
        int runTimeoutSeconds = agent.getRunTimeoutSeconds() != null && agent.getRunTimeoutSeconds() > 0
                ? agent.getRunTimeoutSeconds()
                : 180;
        int toolResultMaxChars = agent.getToolResultMaxChars() != null && agent.getToolResultMaxChars() > 0
                ? agent.getToolResultMaxChars()
                : ToolResultTruncator.DEFAULT_MAX_CHARS;

        AtomicBoolean timedOut = new AtomicBoolean(false);
        ScheduledFuture<?> timeoutTask = timeoutScheduler.schedule(() -> {
            timedOut.set(true);
            token.cancel();
        }, runTimeoutSeconds, TimeUnit.SECONDS);

        int stepsExecuted = 0;
        int toolCallsExecuted = 0;
        int totalPromptTokens = 0;
        int totalCompletionTokens = 0;

        try {
            LlmProtocol protocol = LlmProtocol.fromCode(provider.getProtocol());
            LlmClient llmClient = llmClientRegistry.getClient(protocol);
            String apiKey = cryptoService.decrypt(provider.getApiKeyEncrypted());
            Map<String, String> extraHeaders = decryptHeaders(provider.getExtraHeadersEnc());
            Integer effectiveMaxTokens = agent.getMaxTokens() != null ? agent.getMaxTokens() : model.getMaxOutputTokens();
            int providerTimeout = provider.getTimeoutSeconds() != null && provider.getTimeoutSeconds() > 0
                    ? provider.getTimeoutSeconds()
                    : 120;
            boolean allowTools = Boolean.TRUE.equals(model.getSupportTools());
            if (agent.usesKnowledgeTool() && !allowTools) {
                String reason = "工具检索需要支持工具调用的对话模型";
                return finishFailed(context.runId(), RunFailureCode.KNOWLEDGE_ERROR, reason, reason, 0, 0, 0, 0,
                        startNanos, effectiveListener);
            }

            List<LlmMessage> workingMessages = new ArrayList<>(context.historyMessages());
            KnowledgeContext.Prompt prompt;
            try {
                prompt = knowledge.prepare(context, token);
            } catch (RuntimeException ex) {
                if (token.isCancelled()) {
                    return finishCancelledOrTimedOut(context.runId(), timedOut.get(), 0, 0, 0, 0, startNanos, effectiveListener);
                }
                log.warn("Knowledge retrieval failed: runId={}, type={}", context.runId(), ex.getClass().getName());
                String reason = "知识库检索失败，请稍后重试或检查知识库配置";
                return finishFailed(context.runId(), RunFailureCode.KNOWLEDGE_ERROR, reason, reason, 0, 0, 0, 0,
                        startNanos, effectiveListener);
            }
            workingMessages.add(LlmMessage.user(prompt.user()));
            var tools = new RunTools(allowTools ? context.toolRegistry() : ToolRegistry.empty(), mcpToolRouter,
                    prompt.search(), trace -> knowledge.record(context.runId(), trace));

            for (int step = 1; step <= maxSteps; step++) {
                if (token.isCancelled()) {
                    return finishCancelledOrTimedOut(
                            context.runId(), timedOut.get(), stepsExecuted, toolCallsExecuted,
                            totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                    );
                }

                stepsExecuted = step;
                safeEmit(effectiveListener, new AgentEvent.StepStarted(step));

                LlmRequest request = new LlmRequest(
                        provider.getBaseUrl(),
                        apiKey,
                        extraHeaders,
                        model.getModelCode(),
                        prompt.system(),
                        workingMessages,
                        tools.definitions(),
                        agent.getTemperature(),
                        effectiveMaxTokens,
                        Math.min(providerTimeout, runTimeoutSeconds)
                );

                LlmResponse response = invokeLlmWithRetry(llmClient, request, effectiveListener, token);

                totalPromptTokens += response.tokenUsage().promptTokens();
                totalCompletionTokens += response.tokenUsage().completionTokens();

                if (token.isCancelled()) {
                    return finishCancelledOrTimedOut(
                            context.runId(), timedOut.get(), stepsExecuted, toolCallsExecuted,
                            totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                    );
                }

                if (response.toolCalls().isEmpty()) {
                    persistAssistantMessage(
                            context.sessionId(),
                            context.runId(),
                            response.text(),
                            response.reasoningContent(),
                            null
                    );
                    long durationMs = nanosToMs(System.nanoTime() - startNanos);
                    agentRunMapper.updateFinished(
                            context.runId(),
                            AgentRunStatus.COMPLETED.name(),
                            stepsExecuted,
                            toolCallsExecuted,
                            totalPromptTokens,
                            totalCompletionTokens,
                            null,
                            LocalDateTime.now(ZoneOffset.UTC),
                            durationMs
                    );
                    safeEmit(effectiveListener, new AgentEvent.RunCompleted(
                            context.runId(),
                            response.text(),
                            stepsExecuted,
                            totalPromptTokens,
                            totalCompletionTokens
                    ));
                    return new AgentRunResult(
                            context.runId(),
                            AgentRunStatus.COMPLETED,
                            response.text(),
                            stepsExecuted,
                            toolCallsExecuted,
                            totalPromptTokens,
                            totalCompletionTokens,
                            null,
                            durationMs
                    );
                }

                String toolCallsJson = objectMapper.writeValueAsString(
                        response.toolCalls().stream().map(RunTools::forHistory).toList());
                persistAssistantMessage(
                        context.sessionId(),
                        context.runId(),
                        emptyToNull(response.text()),
                        emptyToNull(response.reasoningContent()),
                        toolCallsJson
                );
                workingMessages.add(LlmMessage.assistant(
                        response.text(),
                        response.reasoningContent(),
                        response.toolCalls()
                ));

                for (ToolCall toolCall : response.toolCalls()) {
                    if (token.isCancelled()) {
                        return finishCancelledOrTimedOut(
                                context.runId(), timedOut.get(), stepsExecuted, toolCallsExecuted,
                                totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                        );
                    }

                    safeEmit(effectiveListener, new AgentEvent.ToolCallStarted(
                            toolCall.id(),
                            tools.toolName(toolCall),
                            tools.displayName(toolCall),
                            RunTools.forHistory(toolCall).argumentsJson()
                    ));

                    var outcome = tools.execute(toolCall, toolResultMaxChars, token);
                    var toolResult = outcome.result();
                    toolCallsExecuted++;

                    if (token.isCancelled()) {
                        return finishCancelledOrTimedOut(
                                context.runId(), timedOut.get(), stepsExecuted, toolCallsExecuted,
                                totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                        );
                    }

                    persistToolMessage(
                            context.sessionId(),
                            context.runId(),
                            toolCall.id(),
                            toolCall.name(),
                            outcome.historyContent(),
                            toolResult.isError()
                    );
                    workingMessages.add(LlmMessage.toolResult(
                            toolCall.id(),
                            toolCall.name(),
                            toolResult.content(),
                            toolResult.isError()
                    ));

                    safeEmit(effectiveListener, new AgentEvent.ToolCallFinished(
                            toolCall.id(),
                            toolResult.displayName(),
                            toolResult.isError(),
                            toolResult.durationMs(),
                            buildPreview(outcome.historyContent())
                    ));
                }
            }

            String fallbackText = "任务执行步数已达到上限（" + maxSteps + " 步），请拆解问题或稍后重试。";
            persistAssistantMessage(context.sessionId(), context.runId(), fallbackText, null, null);
            long durationMs = nanosToMs(System.nanoTime() - startNanos);
            agentRunMapper.updateFinished(
                    context.runId(),
                    AgentRunStatus.MAX_STEPS_EXCEEDED.name(),
                    stepsExecuted,
                    toolCallsExecuted,
                    totalPromptTokens,
                    totalCompletionTokens,
                    fallbackText,
                    LocalDateTime.now(ZoneOffset.UTC),
                    durationMs
            );
            safeEmit(effectiveListener, new AgentEvent.RunFailed(
                    context.runId(),
                    RunFailureCode.MAX_STEPS_EXCEEDED,
                    fallbackText
            ));
            return new AgentRunResult(
                    context.runId(),
                    AgentRunStatus.MAX_STEPS_EXCEEDED,
                    fallbackText,
                    stepsExecuted,
                    toolCallsExecuted,
                    totalPromptTokens,
                    totalCompletionTokens,
                    fallbackText,
                    durationMs
            );
        } catch (LlmApiException ex) {
            if (token.isCancelled()) {
                return finishCancelledOrTimedOut(
                        context.runId(), timedOut.get(), stepsExecuted, toolCallsExecuted,
                        totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                );
            }
            // A provider error can echo the submitted prompt, including retrieval queries and excerpts.
            String detail = agent.getKnowledgeBaseIds().length == 0 ? ex.safeMessage()
                    : "对话模型请求失败（状态码 " + ex.statusCode() + "）";
            String userMsg = ex.retryable()
                    ? "模型服务暂时繁忙，请稍后重试（" + detail + "）"
                    : "模型调用失败：" + detail;
            return finishFailed(
                    context.runId(), RunFailureCode.LLM_ERROR, userMsg, detail,
                    stepsExecuted, toolCallsExecuted, totalPromptTokens, totalCompletionTokens,
                    startNanos, effectiveListener
            );
        } catch (RuntimeException ex) {
            if (token.isCancelled()) {
                return finishCancelledOrTimedOut(
                        context.runId(), timedOut.get(), stepsExecuted, toolCallsExecuted,
                        totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                );
            }
            log.error("Agent run failed unexpectedly: runId={}, type={}", context.runId(), ex.getClass().getName());
            String safeErr = "任务执行异常，请稍后重试";
            return finishFailed(
                    context.runId(), RunFailureCode.INTERNAL_ERROR, safeErr, safeErr,
                    stepsExecuted, toolCallsExecuted, totalPromptTokens, totalCompletionTokens,
                    startNanos, effectiveListener
            );
        } finally {
            timeoutTask.cancel(false);
        }
    }

    private LlmResponse invokeLlmWithRetry(
            LlmClient llmClient,
            LlmRequest request,
            AgentEventListener listener,
            CancellationToken token
    ) {
        int attempt = 0;
        while (true) {
            AtomicBoolean emittedAny = new AtomicBoolean(false);
            LlmStreamHandler streamHandler = new LlmStreamHandler() {
                @Override
                public void onReasoningDelta(String delta) {
                    if (delta != null && !delta.isEmpty()) {
                        emittedAny.set(true);
                        safeEmit(listener, new AgentEvent.ReasoningDelta(delta));
                    }
                }

                @Override
                public void onTextDelta(String delta) {
                    if (delta != null && !delta.isEmpty()) {
                        emittedAny.set(true);
                        safeEmit(listener, new AgentEvent.TextDelta(delta));
                    }
                }
            };

            try {
                return llmClient.streamChat(request, streamHandler, token);
            } catch (LlmApiException ex) {
                if (!ex.retryable() || emittedAny.get() || token.isCancelled() || attempt >= MAX_PRE_STREAM_RETRIES) {
                    throw ex;
                }
                long sleepMs = RETRY_BACKOFF_MS[Math.min(attempt, RETRY_BACKOFF_MS.length - 1)];
                attempt++;
                log.warn("Retryable LLM error before first byte (attempt {}), status={}", attempt, ex.statusCode());
                sleepQuietly(sleepMs, token);
                if (token.isCancelled()) {
                    throw ex;
                }
            }
        }
    }

    private AgentRunResult finishCancelledOrTimedOut(
            long runId,
            boolean isTimeout,
            int steps,
            int toolCalls,
            int promptTokens,
            int completionTokens,
            long startNanos,
            AgentEventListener listener
    ) {
        long durationMs = nanosToMs(System.nanoTime() - startNanos);
        AgentRunStatus status = isTimeout ? AgentRunStatus.TIMEOUT : AgentRunStatus.FAILED;
        RunFailureCode errorCode = isTimeout ? RunFailureCode.TIMEOUT : RunFailureCode.CANCELLED;
        String userMessage = isTimeout ? "任务执行超时，请缩小查询范围重试" : "运行已停止";

        agentRunMapper.updateFinished(
                runId,
                status.name(),
                steps,
                toolCalls,
                promptTokens,
                completionTokens,
                userMessage,
                LocalDateTime.now(ZoneOffset.UTC),
                durationMs
        );
        safeEmit(listener, new AgentEvent.RunFailed(runId, errorCode, userMessage));
        return new AgentRunResult(
                runId, status, "", steps, toolCalls, promptTokens, completionTokens, userMessage, durationMs
        );
    }

    private AgentRunResult finishFailed(
            long runId,
            RunFailureCode errorCode,
            String userMessage,
            String errorMessage,
            int steps,
            int toolCalls,
            int promptTokens,
            int completionTokens,
            long startNanos,
            AgentEventListener listener
    ) {
        long durationMs = nanosToMs(System.nanoTime() - startNanos);
        agentRunMapper.updateFinished(
                runId,
                AgentRunStatus.FAILED.name(),
                steps,
                toolCalls,
                promptTokens,
                completionTokens,
                truncateSimple(errorMessage, 1000),
                LocalDateTime.now(ZoneOffset.UTC),
                durationMs
        );
        safeEmit(listener, new AgentEvent.RunFailed(runId, errorCode, userMessage));
        return new AgentRunResult(
                runId, AgentRunStatus.FAILED, "", steps, toolCalls, promptTokens, completionTokens, errorMessage, durationMs
        );
    }

    private void persistAssistantMessage(
            long sessionId,
            long runId,
            String content,
            String reasoningContent,
            String toolCallsJson
    ) {
        ChatMessageEntity msg = new ChatMessageEntity();
        msg.setSessionId(sessionId);
        msg.setRunId(runId);
        msg.setRole("ASSISTANT");
        msg.setContent(content);
        msg.setReasoningContent(emptyToNull(reasoningContent));
        msg.setToolCallsJson(toolCallsJson);
        msg.setIsToolError(false);
        chatMessageMapper.insert(msg);
    }

    private void persistToolMessage(
            long sessionId,
            long runId,
            String toolCallId,
            String toolName,
            String content,
            boolean isError
    ) {
        ChatMessageEntity msg = new ChatMessageEntity();
        msg.setSessionId(sessionId);
        msg.setRunId(runId);
        msg.setRole("TOOL");
        msg.setToolCallId(toolCallId);
        msg.setToolName(toolName);
        msg.setContent(content);
        msg.setIsToolError(isError);
        chatMessageMapper.insert(msg);
    }

    private Map<String, String> decryptHeaders(String encrypted) {
        if (encrypted == null || encrypted.isBlank()) {
            return Map.of();
        }
        String json = cryptoService.decrypt(encrypted);
        return objectMapper.readValue(json, new TypeReference<>() {});
    }

    private static void safeEmit(AgentEventListener listener, AgentEvent event) {
        try {
            listener.onEvent(event);
        } catch (RuntimeException ex) {
            log.debug("AgentEventListener threw exception on {}: {}", event.eventType(), ex.getMessage());
        }
    }

    private static void sleepQuietly(long millis, CancellationToken token) {
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(millis);
        while (!token.isCancelled()) {
            long remainingMs = TimeUnit.NANOSECONDS.toMillis(deadline - System.nanoTime());
            if (remainingMs <= 0) {
                return;
            }
            try {
                Thread.sleep(Math.min(remainingMs, 100L));
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                return;
            }
        }
    }

    private static String buildPreview(String content) {
        if (content == null || content.isEmpty()) {
            return "";
        }
        if (content.length() <= TOOL_PREVIEW_MAX_CHARS) {
            return content;
        }
        int cut = TOOL_PREVIEW_MAX_CHARS;
        if (Character.isHighSurrogate(content.charAt(cut - 1))) {
            cut--;
        }
        return content.substring(0, cut) + "...";
    }

    private static String truncateSimple(String text, int maxLen) {
        if (text == null) {
            return null;
        }
        return text.length() <= maxLen ? text : text.substring(0, maxLen) + "...";
    }

    private static String emptyToNull(String text) {
        return (text == null || text.isEmpty()) ? null : text;
    }

    private static long nanosToMs(long nanos) {
        return Math.max(1L, nanos / 1_000_000L);
    }

    @Override
    public void destroy() {
        timeoutScheduler.shutdownNow();
    }
}
