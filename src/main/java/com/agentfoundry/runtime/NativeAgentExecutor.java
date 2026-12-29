package com.agentfoundry.runtime;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.gateway.LlmApiException;
import com.agentfoundry.gateway.LlmClient;
import com.agentfoundry.gateway.LlmClientRegistry;
import com.agentfoundry.gateway.LlmMessage;
import com.agentfoundry.gateway.LlmProtocol;
import com.agentfoundry.gateway.LlmRequest;
import com.agentfoundry.gateway.LlmResponse;
import com.agentfoundry.gateway.LlmStreamHandler;
import com.agentfoundry.gateway.ToolChoice;
import com.agentfoundry.gateway.ToolDefinition;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.ToolRegistry;
import com.agentfoundry.mcp.ToolResultTruncator;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.DisposableBean;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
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
    private static final String FINAL_STEP_SYSTEM_HINT =
            "\n当前已达到最后一步推理上限，不可再调用工具。请直接基于已有信息总结回答；若有未完成项或缺少的数据，请明确说明。";
    private static final String FINAL_STEP_USER_REMINDER =
            "【系统提示】当前已达到本轮最大推理步数上限，禁止再调用任何工具。请直接基于以上已执行和已获取的结果向用户总结当前进展，并明确说明未完成或可继续的事项。";
    private static final String TRUNCATED_OUTPUT_NOTICE =
            "\n\n（注：回复已达到单次最大输出长度限制，内容可能不完整。）";
    private static final String CONTENT_FILTER_NOTICE =
            "（模型触发安全过滤，未返回完整内容。）";

    private final LlmClientRegistry llmClientRegistry;
    private final McpToolRouter mcpToolRouter;
    private final ObjectMapper objectMapper;
    private final KnowledgeContext knowledge;
    private final ScheduledExecutorService timeoutScheduler;
    private final ModelAdmission modelAdmission;

    public NativeAgentExecutor(
            LlmClientRegistry llmClientRegistry,
            McpToolRouter mcpToolRouter,
            ObjectMapper objectMapper,
            KnowledgeContext knowledge
    ) {
        this(llmClientRegistry, mcpToolRouter, objectMapper, knowledge, ModelAdmission.MAX_ACTIVE, ModelAdmission.MAX_WAITING);
    }

    @Autowired
    NativeAgentExecutor(LlmClientRegistry llmClientRegistry, McpToolRouter mcpToolRouter,
                        ObjectMapper objectMapper, KnowledgeContext knowledge,
                        @Value("${runtime.model-max-active}") int active,
                        @Value("${runtime.model-max-waiting}") int waiting) {
        this.modelAdmission = new ModelAdmission(active, waiting);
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
        int totalCachedPromptTokens = 0;

        try {
            LlmClient llmClient = llmClientRegistry.getClient(model.protocol());
            var lowEffort = new AtomicBoolean(agent.lowReasoningEffort() && model.protocol() == LlmProtocol.OPENAI);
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
                if (!agent.knowledgeBaseIds().isEmpty() && !agent.usesKnowledgeTool()) {
                    safeEmit(effectiveListener, new AgentEvent.RetrievalStarted());
                }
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
            var toolCoordinator = new ToolExecutionCoordinator(tools, new ToolLoopGuard(objectMapper));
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
                // Preserve system prompt + tools prefix for prompt cache hits while enforcing tool_choice=none
                // plus a recency-position user reminder (not persisted) so tool-heavy models stop calling tools.
                List<ToolDefinition> stepTools = availableTools;
                ToolChoice stepToolChoice = (finalizeWithoutTools && !availableTools.isEmpty())
                        ? ToolChoice.NONE
                        : ToolChoice.AUTO;
                String stepSystemPrompt = prompt.system();
                List<LlmMessage> stepWorkingMessages = workingMessages;
                if (finalizeWithoutTools) {
                    List<LlmMessage> withReminder = new ArrayList<>(workingMessages.size() + 1);
                    withReminder.addAll(workingMessages);
                    if (!withReminder.isEmpty() && withReminder.getLast().role() == com.agentfoundry.gateway.LlmRole.USER) {
                        String existing = withReminder.getLast().content();
                        String merged = (existing == null || existing.isBlank())
                                ? FINAL_STEP_USER_REMINDER
                                : existing + "\n\n" + FINAL_STEP_USER_REMINDER;
                        withReminder.set(withReminder.size() - 1, LlmMessage.user(merged));
                    } else {
                        withReminder.add(LlmMessage.user(FINAL_STEP_USER_REMINDER));
                    }
                    stepWorkingMessages = withReminder;
                }

                ContextBudgetManager.PreparedContext prepared = contextBudget.prepare(
                        stepSystemPrompt, stepTools, stepWorkingMessages, currentTurnStartIndex
                );
                if (prepared.compacted()) {
                    log.info("Context budget compacted working view: runId={}, step={}, estimatedTokens={}, maskedTools={}, droppedHistoryTurns={}",
                            context.runId(), step, prepared.estimatedPromptTokens(),
                            prepared.maskedToolResults(), prepared.droppedHistoryTurns());
                }

                ContextBudgetManager.PreparedContext initialPrepared = prepared;
                LlmResponse response;
                try {
                    response = invokeLlmWithRetry(
                            context.runId(), model.baseUrl(), llmClient, lowEffort,
                            timeoutSec -> new LlmRequest(
                                    model.baseUrl(),
                                    model.apiKey(),
                                    model.extraHeaders(),
                                    model.modelCode(),
                                    stepSystemPrompt,
                                    initialPrepared.messages(),
                                    stepTools,
                                    agent.temperature(),
                                    effectiveMaxTokens,
                                    timeoutSec,
                                    stepToolChoice,
                                    lowEffort.get()
                            ),
                            deadlineNanos,
                            providerTimeout,
                            timedOut,
                            effectiveListener,
                            token
                    );
                } catch (LlmApiException ex) {
                    if (stepToolChoice == ToolChoice.NONE && !effortRejected(ex)
                            && !token.isCancelled()
                            && (ex.statusCode() == 400 || ex.statusCode() == 422)) {
                        log.info("Provider rejected tool_choice=none on final step (status={}), falling back to omitting tools: runId={}",
                                ex.statusCode(), context.runId());
                        String fallbackSystemPrompt = prompt.system() + FINAL_STEP_SYSTEM_HINT;
                        prepared = contextBudget.prepare(
                                fallbackSystemPrompt, List.of(), stepWorkingMessages, currentTurnStartIndex
                        );
                        ContextBudgetManager.PreparedContext fallbackPrepared = prepared;
                        response = invokeLlmWithRetry(
                                context.runId(), model.baseUrl(), llmClient, lowEffort,
                                timeoutSec -> new LlmRequest(
                                        model.baseUrl(),
                                        model.apiKey(),
                                        model.extraHeaders(),
                                        model.modelCode(),
                                        fallbackSystemPrompt,
                                        fallbackPrepared.messages(),
                                        List.of(),
                                        agent.temperature(),
                                        effectiveMaxTokens,
                                        timeoutSec,
                                        ToolChoice.AUTO,
                                        lowEffort.get()
                                ),
                                deadlineNanos,
                                providerTimeout,
                                timedOut,
                                effectiveListener,
                                token
                        );
                    } else {
                        throw ex;
                    }
                }

                int stepPromptTokens = response.tokenUsage().promptTokens();
                int stepCompletionTokens = response.tokenUsage().completionTokens();
                int stepCachedPromptTokens = response.tokenUsage().cachedPromptTokens();
                totalPromptTokens += stepPromptTokens;
                totalCompletionTokens += stepCompletionTokens;
                totalCachedPromptTokens += stepCachedPromptTokens;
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
                            prepared.compacted(),
                            stepCachedPromptTokens
                    ));
                    safeEmit(effectiveListener, new AgentEvent.RunCompleted(
                            context.runId(),
                            finalText,
                            stepsExecuted,
                            totalPromptTokens,
                            totalCompletionTokens,
                            totalCachedPromptTokens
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

                ToolExecutionCoordinator.StepExecutionResult stepToolsResult = toolCoordinator.executeStep(
                        context.runId(),
                        step,
                        response.toolCalls(),
                        toolResultMaxChars,
                        effectiveListener,
                        token,
                        completed -> {
                            var call = completed.call();
                            var outcome = completed.outcome();
                            var toolResult = outcome.result();
                            recorder.recordToolMessage(
                                    context.sessionId(),
                                    context.runId(),
                                    call.id(),
                                    call.name(),
                                    outcome.historyContent(),
                                    toolResult.isError()
                            );
                            workingMessages.add(LlmMessage.toolResult(
                                    call.id(),
                                    call.name(),
                                    toolResult.content(),
                                    toolResult.isError()
                            ));
                        }
                );
                toolCallsExecuted += stepToolsResult.executedCount();
                if (stepToolsResult.cancelled()) {
                    return finishCancelledOrTimedOut(
                            recorder, context.runId(), timedOut.get(), stepsExecuted, toolCallsExecuted,
                            totalPromptTokens, totalCompletionTokens, startNanos, effectiveListener
                    );
                }

                safeEmit(effectiveListener, new AgentEvent.StepFinished(
                        step,
                        response.finishReason(),
                        stepPromptTokens,
                        stepCompletionTokens,
                        nanosToMs(System.nanoTime() - stepStartNanos),
                        stepToolsResult.executedCount(),
                        prepared.compacted(),
                        stepCachedPromptTokens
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

    private static boolean effortRejected(LlmApiException error) {
        return (error.statusCode() == 400 || error.statusCode() == 422)
                && error.safeMessage() != null && error.safeMessage().contains("reasoning_effort");
    }

    private LlmResponse invokeLlmWithRetry(
            long runId, String endpoint, LlmClient llmClient, AtomicBoolean lowEffort,
            IntFunction<LlmRequest> requestFactory,
            long deadlineNanos,
            int providerTimeoutSeconds,
            AtomicBoolean timedOut,
            AgentEventListener listener,
            CancellationToken token
    ) {
        long started = System.nanoTime();
        int attempt = 0;
        while (true) {
            AtomicBoolean emittedAny = new AtomicBoolean(false);
            LlmStreamHandler streamHandler = new LlmStreamHandler() {
                private boolean firstReasoning;
                private boolean firstBody;

                @Override
                public void onReasoningDelta(String delta) {
                    if (delta != null && !delta.isEmpty()) {
                        emittedAny.set(true);
                        if (!firstReasoning && !delta.isBlank()) {
                            firstReasoning = true;
                            log.debug("Model first reasoning: runId={}, durationMs={}", runId,
                                    TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started));
                        }
                        safeEmit(listener, new AgentEvent.ReasoningDelta(delta));
                    }
                }

                @Override
                public void onTextDelta(String delta) {
                    if (delta != null && !delta.isEmpty()) {
                        emittedAny.set(true);
                        if (!firstBody && !delta.isBlank()) {
                            firstBody = true;
                            log.debug("Model first body: runId={}, durationMs={}", runId,
                                    TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started));
                        }
                        safeEmit(listener, new AgentEvent.TextDelta(delta));
                    }
                }
            };

            long queuedAt = System.nanoTime();
            try (var permit = modelAdmission.acquire(endpoint, deadlineNanos, token)) {
                long waitMs = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - queuedAt);
                if (waitMs > 0) log.debug("Model admission wait: runId={}, durationMs={}", runId, waitMs);
                int timeoutSeconds = remainingTimeoutSeconds(deadlineNanos, providerTimeoutSeconds);
                if (timeoutSeconds <= 0 || token.isCancelled()) {
                    throw new LlmApiException(0, false, "模型请求已停止");
                }
                LlmRequest request = requestFactory.apply(timeoutSeconds);
                LlmResponse response = llmClient.streamChat(request, streamHandler, token);
                if (response.isIncompleteStream() && !token.isCancelled()) {
                    throw new LlmApiException(0, true, "模型流式响应提前中断");
                }
                return response;
            } catch (LlmApiException ex) {
                if (!token.isCancelled() && deadlineNanos - System.nanoTime() <= 0) {
                    timedOut.set(true);
                    token.cancel();
                }
                if (emittedAny.get() || token.isCancelled() || attempt >= MAX_PRE_STREAM_RETRIES) {
                    throw ex;
                }
                // Only an explicit parameter rejection may fall back, once per run, before any stream output.
                if (effortRejected(ex) && lowEffort.compareAndSet(true, false)) {
                    attempt++;
                    log.debug("Provider rejected reasoning_effort, using default: runId={}", runId);
                    continue;
                }
                if (!ex.retryable()) throw ex;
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
