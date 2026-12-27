package com.agentfoundry.runtime;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.gateway.LlmApiException;
import com.agentfoundry.gateway.LlmClient;
import com.agentfoundry.gateway.LlmClientRegistry;
import com.agentfoundry.gateway.LlmMessage;
import com.agentfoundry.gateway.LlmRequest;
import com.agentfoundry.gateway.LlmResponse;
import com.agentfoundry.gateway.LlmStreamHandler;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.gateway.ToolDefinition;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.ToolExecutionResult;
import com.agentfoundry.mcp.ToolRegistry;
import com.agentfoundry.mcp.ToolResultTruncator;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.DisposableBean;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.IntFunction;

@Component
public class NativeAgentExecutor implements AgentExecutor, DisposableBean {

    private static final Logger log = LoggerFactory.getLogger(NativeAgentExecutor.class);
    private static final int MAX_PRE_STREAM_RETRIES = 2;
    private static final long[] RETRY_BACKOFF_MS = {500L, 1500L};
    private static final int TOOL_PREVIEW_MAX_CHARS = 400;
    private static final String FINAL_STEP_SYSTEM_HINT =
            "\n当前已达到最后一步推理上限，不可再调用工具。请直接基于已有信息总结回答；若有未完成项或缺少的数据，请明确说明。";
    private static final String TRUNCATED_OUTPUT_NOTICE =
            "\n\n（注：回复已达到单次最大输出长度限制，内容可能不完整。）";
    private static final String CONTENT_FILTER_NOTICE =
            "（模型触发安全过滤，未返回完整内容。）";

    private final LlmClientRegistry llmClientRegistry;
    private final McpToolRouter mcpToolRouter;
    private final ObjectMapper objectMapper;
    private final KnowledgeContext knowledge;
    private final ScheduledExecutorService timeoutScheduler;

    public NativeAgentExecutor(
            LlmClientRegistry llmClientRegistry,
            McpToolRouter mcpToolRouter,
            ObjectMapper objectMapper,
            KnowledgeContext knowledge
    ) {
        this.llmClientRegistry = llmClientRegistry;
        this.mcpToolRouter = mcpToolRouter;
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
        RunRecorder recorder = context.recorder();

        long startNanos = System.nanoTime();
        AgentRunSpec agent = context.agent();
        ModelEndpoint model = context.model();

        int maxSteps = agent.maxSteps() > 0 ? agent.maxSteps() : 10;
        int runTimeoutSeconds = agent.runTimeoutSeconds() > 0 ? agent.runTimeoutSeconds() : 180;
        long deadlineNanos = startNanos + TimeUnit.SECONDS.toNanos(runTimeoutSeconds);
        int toolResultMaxChars = agent.toolResultMaxChars() > 0
                ? agent.toolResultMaxChars()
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
            LlmClient llmClient = llmClientRegistry.getClient(model.protocol());
            Integer effectiveMaxTokens = agent.maxTokens() != null ? agent.maxTokens() : model.maxOutputTokens();
            int providerTimeout = model.timeoutSeconds() > 0 ? model.timeoutSeconds() : 120;
            boolean allowTools = model.supportTools();
            if (agent.usesKnowledgeTool() && !allowTools) {
                String reason = "工具检索需要支持工具调用的对话模型";
                return finishFailed(recorder, context.runId(), RunFailureCode.KNOWLEDGE_ERROR, reason, reason,
                        0, 0, 0, 0, startNanos, effectiveListener);
            }

            List<LlmMessage> workingMessages = new ArrayList<>(context.historyMessages());
            KnowledgeContext.Prompt prompt;
            try {
                prompt = knowledge.prepare(context, token);
            } catch (RuntimeException ex) {
                if (token.isCancelled()) {
                    return finishCancelledOrTimedOut(recorder, context.runId(), timedOut.get(),
                            0, 0, 0, 0, startNanos, effectiveListener);
                }
                log.warn("Knowledge retrieval failed: runId={}, type={}", context.runId(), ex.getClass().getName());
                String reason = "知识库检索失败，请稍后重试或检查知识库配置";
                return finishFailed(recorder, context.runId(), RunFailureCode.KNOWLEDGE_ERROR, reason, reason,
                        0, 0, 0, 0, startNanos, effectiveListener);
            }
            int currentTurnStartIndex = workingMessages.size();
            workingMessages.add(LlmMessage.user(prompt.user()));
            var tools = new RunTools(allowTools ? context.toolRegistry() : ToolRegistry.empty(), mcpToolRouter,
                    prompt.search(), trace -> knowledge.record(recorder, context.runId(), trace));
            var loopGuard = new ToolLoopGuard(objectMapper);
            var contextBudget = new ContextBudgetManager(model.effectiveContextWindow(), effectiveMaxTokens, objectMapper);

            for (int step = 1; step <= maxSteps; step++) {
                if (token.isCancelled()) {
                    return finishCancelledOrTimedOut(
                            recorder, context.runId(), timedOut.get(), stepsExecuted, toolCallsExecuted,
                            totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                    );
                }

                int stepTimeoutSeconds = remainingTimeoutSeconds(deadlineNanos, providerTimeout);
                if (stepTimeoutSeconds <= 0) {
                    timedOut.set(true);
                    token.cancel();
                    return finishCancelledOrTimedOut(
                            recorder, context.runId(), true, stepsExecuted, toolCallsExecuted,
                            totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                    );
                }

                long stepStartNanos = System.nanoTime();
                stepsExecuted = step;
                safeEmit(effectiveListener, new AgentEvent.StepStarted(step));

                List<ToolDefinition> availableTools = tools.definitions();
                boolean finalStep = (step == maxSteps);
                boolean finalizeWithoutTools = finalStep && (!availableTools.isEmpty() || toolCallsExecuted > 0);
                List<ToolDefinition> stepTools = finalizeWithoutTools ? List.of() : availableTools;
                String stepSystemPrompt = finalizeWithoutTools
                        ? prompt.system() + FINAL_STEP_SYSTEM_HINT
                        : prompt.system();

                ContextBudgetManager.PreparedContext prepared = contextBudget.prepare(
                        stepSystemPrompt, stepTools, workingMessages, currentTurnStartIndex
                );
                if (prepared.compacted()) {
                    log.info("Context budget compacted working view: runId={}, step={}, estimatedTokens={}, maskedTools={}, droppedHistoryTurns={}",
                            context.runId(), step, prepared.estimatedPromptTokens(),
                            prepared.maskedToolResults(), prepared.droppedHistoryTurns());
                }

                LlmResponse response = invokeLlmWithRetry(
                        llmClient,
                        timeoutSec -> new LlmRequest(
                                model.baseUrl(),
                                model.apiKey(),
                                model.extraHeaders(),
                                model.modelCode(),
                                stepSystemPrompt,
                                prepared.messages(),
                                stepTools,
                                agent.temperature(),
                                effectiveMaxTokens,
                                timeoutSec
                        ),
                        deadlineNanos,
                        providerTimeout,
                        timedOut,
                        effectiveListener,
                        token
                );

                int stepPromptTokens = response.tokenUsage().promptTokens();
                int stepCompletionTokens = response.tokenUsage().completionTokens();
                totalPromptTokens += stepPromptTokens;
                totalCompletionTokens += stepCompletionTokens;
                contextBudget.observeActualPromptTokens(prepared.estimatedPromptTokens(), stepPromptTokens);

                if (token.isCancelled()) {
                    return finishCancelledOrTimedOut(
                            recorder, context.runId(), timedOut.get(), stepsExecuted, toolCallsExecuted,
                            totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                    );
                }

                if (response.toolCalls().isEmpty()) {
                    String finalText = response.text();
                    if (response.isTruncatedByLength()) {
                        log.warn("LLM response truncated by max_tokens: runId={}, step={}, finishReason={}",
                                context.runId(), step, response.finishReason());
                        safeEmit(effectiveListener, new AgentEvent.TextDelta(TRUNCATED_OUTPUT_NOTICE));
                        finalText = finalText + TRUNCATED_OUTPUT_NOTICE;
                    } else if (finalText.isBlank() && "content_filter".equalsIgnoreCase(response.finishReason())) {
                        safeEmit(effectiveListener, new AgentEvent.TextDelta(CONTENT_FILTER_NOTICE));
                        finalText = CONTENT_FILTER_NOTICE;
                    }
                    recorder.recordAssistantMessage(
                            context.sessionId(),
                            context.runId(),
                            finalText,
                            emptyToNull(response.reasoningContent()),
                            null
                    );
                    long durationMs = nanosToMs(System.nanoTime() - startNanos);
                    recorder.recordRunFinished(
                            context.runId(),
                            AgentRunStatus.COMPLETED,
                            stepsExecuted,
                            toolCallsExecuted,
                            totalPromptTokens,
                            totalCompletionTokens,
                            null,
                            LocalDateTime.now(ZoneOffset.UTC),
                            durationMs
                    );
                    safeEmit(effectiveListener, new AgentEvent.StepFinished(
                            step,
                            response.finishReason(),
                            stepPromptTokens,
                            stepCompletionTokens,
                            nanosToMs(System.nanoTime() - stepStartNanos),
                            0,
                            prepared.compacted()
                    ));
                    safeEmit(effectiveListener, new AgentEvent.RunCompleted(
                            context.runId(),
                            finalText,
                            stepsExecuted,
                            totalPromptTokens,
                            totalCompletionTokens
                    ));
                    return new AgentRunResult(
                            context.runId(),
                            AgentRunStatus.COMPLETED,
                            finalText,
                            stepsExecuted,
                            toolCallsExecuted,
                            totalPromptTokens,
                            totalCompletionTokens,
                            null,
                            durationMs
                    );
                }

                if (response.isTruncatedByLength()) {
                    log.warn("LLM tool call truncated by max_tokens: runId={}, step={}, finishReason={}",
                            context.runId(), step, response.finishReason());
                    String reason = "模型输出达到最大长度限制，工具调用参数被截断，请增大最大输出 Token 或拆解问题后重试";
                    return finishFailed(
                            recorder, context.runId(), RunFailureCode.LLM_ERROR, reason, reason,
                            stepsExecuted, toolCallsExecuted, totalPromptTokens, totalCompletionTokens,
                            startNanos, effectiveListener
                    );
                }

                if (finalStep) {
                    // Do not execute tools on the final step when no subsequent inference step exists to consume results.
                    break;
                }

                String toolCallsJson = objectMapper.writeValueAsString(
                        response.toolCalls().stream().map(RunTools::forHistory).toList());
                recorder.recordAssistantMessage(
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

                int stepToolCalls = 0;
                for (ToolCall toolCall : response.toolCalls()) {
                    if (token.isCancelled()) {
                        return finishCancelledOrTimedOut(
                                recorder, context.runId(), timedOut.get(), stepsExecuted, toolCallsExecuted,
                                totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                        );
                    }

                    safeEmit(effectiveListener, new AgentEvent.ToolCallStarted(
                            toolCall.id(),
                            tools.toolName(toolCall),
                            tools.displayName(toolCall),
                            RunTools.forHistory(toolCall).argumentsJson()
                    ));

                    var blockedReason = loopGuard.checkBeforeExecute(toolCall);
                    RunTools.Outcome outcome;
                    if (blockedReason.isPresent()) {
                        String blockedMsg = blockedReason.get();
                        log.warn("Tool loop guard blocked repeated call: runId={}, step={}, tool={}",
                                context.runId(), step, tools.toolName(toolCall));
                        outcome = new RunTools.Outcome(
                                new ToolExecutionResult(true, blockedMsg, 0L, tools.displayName(toolCall)),
                                blockedMsg
                        );
                    } else {
                        outcome = tools.execute(toolCall, toolResultMaxChars, token);
                        if (token.isCancelled()) {
                            return finishCancelledOrTimedOut(
                                    recorder, context.runId(), timedOut.get(), stepsExecuted, toolCallsExecuted,
                                    totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                            );
                        }
                        toolCallsExecuted++;
                        stepToolCalls++;
                        loopGuard.recordResult(toolCall, outcome.result().isError());
                    }
                    var toolResult = outcome.result();

                    recorder.recordToolMessage(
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

                safeEmit(effectiveListener, new AgentEvent.StepFinished(
                        step,
                        response.finishReason(),
                        stepPromptTokens,
                        stepCompletionTokens,
                        nanosToMs(System.nanoTime() - stepStartNanos),
                        stepToolCalls,
                        prepared.compacted()
                ));
            }

            if (token.isCancelled()) {
                return finishCancelledOrTimedOut(
                        recorder, context.runId(), timedOut.get(), stepsExecuted, toolCallsExecuted,
                        totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                );
            }

            String fallbackText = "任务执行步数已达到上限（" + maxSteps + " 步），请拆解问题或稍后重试。";
            recorder.recordAssistantMessage(context.sessionId(), context.runId(), fallbackText, null, null);
            long durationMs = nanosToMs(System.nanoTime() - startNanos);
            recorder.recordRunFinished(
                    context.runId(),
                    AgentRunStatus.MAX_STEPS_EXCEEDED,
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
                        recorder, context.runId(), timedOut.get(), stepsExecuted, toolCallsExecuted,
                        totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                );
            }
            // A provider error can echo the submitted prompt, including retrieval queries and excerpts.
            String detail = agent.knowledgeBaseIds().isEmpty() ? ex.safeMessage()
                    : "对话模型请求失败（状态码 " + ex.statusCode() + "）";
            String userMsg = ex.retryable()
                    ? "模型服务暂时繁忙，请稍后重试（" + detail + "）"
                    : "模型调用失败：" + detail;
            return finishFailed(
                    recorder, context.runId(), RunFailureCode.LLM_ERROR, userMsg, detail,
                    stepsExecuted, toolCallsExecuted, totalPromptTokens, totalCompletionTokens,
                    startNanos, effectiveListener
            );
        } catch (RuntimeException ex) {
            if (token.isCancelled()) {
                return finishCancelledOrTimedOut(
                        recorder, context.runId(), timedOut.get(), stepsExecuted, toolCallsExecuted,
                        totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                );
            }
            log.error("Agent run failed unexpectedly: runId={}, type={}", context.runId(), ex.getClass().getName());
            String safeErr = "任务执行异常，请稍后重试";
            return finishFailed(
                    recorder, context.runId(), RunFailureCode.INTERNAL_ERROR, safeErr, safeErr,
                    stepsExecuted, toolCallsExecuted, totalPromptTokens, totalCompletionTokens,
                    startNanos, effectiveListener
            );
        } finally {
            timeoutTask.cancel(false);
        }
    }

    private LlmResponse invokeLlmWithRetry(
            LlmClient llmClient,
            IntFunction<LlmRequest> requestFactory,
            long deadlineNanos,
            int providerTimeoutSeconds,
            AtomicBoolean timedOut,
            AgentEventListener listener,
            CancellationToken token
    ) {
        int attempt = 0;
        while (true) {
            int timeoutSeconds = remainingTimeoutSeconds(deadlineNanos, providerTimeoutSeconds);
            if (timeoutSeconds <= 0) {
                timedOut.set(true);
                token.cancel();
                throw new LlmApiException(0, false, "任务执行超时");
            }
            LlmRequest request = requestFactory.apply(timeoutSeconds);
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
                LlmResponse response = llmClient.streamChat(request, streamHandler, token);
                if (response.isIncompleteStream() && !token.isCancelled()) {
                    throw new LlmApiException(0, true, "模型流式响应提前中断");
                }
                return response;
            } catch (LlmApiException ex) {
                if (!ex.retryable() || emittedAny.get() || token.isCancelled() || attempt >= MAX_PRE_STREAM_RETRIES) {
                    throw ex;
                }
                long remainingMs = TimeUnit.NANOSECONDS.toMillis(deadlineNanos - System.nanoTime());
                if (remainingMs <= 0L) {
                    timedOut.set(true);
                    token.cancel();
                    throw ex;
                }
                long sleepMs = Math.min(RETRY_BACKOFF_MS[Math.min(attempt, RETRY_BACKOFF_MS.length - 1)], remainingMs);
                attempt++;
                log.warn("Retryable LLM error before first byte (attempt {}), status={}", attempt, ex.statusCode());
                sleepQuietly(sleepMs, token);
                if (token.isCancelled()) {
                    throw ex;
                }
                if (deadlineNanos - System.nanoTime() <= 0L) {
                    timedOut.set(true);
                    token.cancel();
                    throw ex;
                }
            }
        }
    }

    private static int remainingTimeoutSeconds(long deadlineNanos, int providerTimeoutSeconds) {
        long remainingNanos = deadlineNanos - System.nanoTime();
        if (remainingNanos <= 0L) {
            return 0;
        }
        long remainingSeconds = (remainingNanos + 999_999_999L) / 1_000_000_000L;
        return (int) Math.min(providerTimeoutSeconds, remainingSeconds);
    }

    private AgentRunResult finishCancelledOrTimedOut(
            RunRecorder recorder,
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

        recorder.recordRunFinished(
                runId,
                status,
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
            RunRecorder recorder,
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
        recorder.recordRunFinished(
                runId,
                AgentRunStatus.FAILED,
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
