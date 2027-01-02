package com.agentfoundry.runtime.internal;

import com.agentfoundry.runtime.api.AgentEvent;
import com.agentfoundry.runtime.api.AgentEventListener;
import com.agentfoundry.runtime.api.AgentRunResult;
import com.agentfoundry.runtime.api.AgentRunStatus;
import com.agentfoundry.runtime.api.ChatModel;
import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.LlmResponse;
import com.agentfoundry.runtime.api.ModelException;
import com.agentfoundry.runtime.api.RunContext;
import com.agentfoundry.runtime.api.RunDeadline;
import com.agentfoundry.runtime.api.RunFailureCode;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;

/** One loop instance per invocation. All platform I/O is supplied by the caller. */
public final class AgentLoop {
    private static final Logger log = LoggerFactory.getLogger(AgentLoop.class);
    private static final ObjectMapper JSON = new ObjectMapper();
    private static final String TRUNCATED = "\n\n（注：回复已达到单次最大输出长度限制，内容可能不完整。）";
    private static final String FILTERED = "（模型触发安全过滤，未返回完整内容。）";

    private final RunContext context;
    private final RunDeadline deadline;
    private final AgentEventListener listener;
    private final RunTools tools;
    private final ToolExecutionCoordinator coordinator;
    private final ModelStep modelStep;
    private final List<LlmMessage> messages;
    private int step;
    private long stepStarted;
    private int calls;
    private int promptTokens;
    private int completionTokens;
    private int cachedTokens;

    public AgentLoop(ChatModel model, RunContext context, AgentEventListener listener, RunDeadline deadline) {
        this.context = context;
        this.deadline = deadline;
        this.listener = listener;
        tools = new RunTools(context.tools());
        coordinator = new ToolExecutionCoordinator(tools, new ToolLoopGuard(JSON));
        var budget = new ContextBudgetManager(context.options().contextWindow(), context.options().maxTokens(), JSON, tools);
        modelStep = new ModelStep(model, context, deadline, this::emit, budget, tools);
        messages = new ArrayList<>(context.historyMessages());
        messages.add(LlmMessage.user(context.currentUserPrompt()));
    }

    public AgentRunResult execute() {
        try {
            for (var tool : context.tools()) {
                if (deadline.stopped()) return stopped();
                var initial = tool.initialCall();
                if (initial == null) continue;
                if (!tool.definition().name().equals(initial.name())) throw new IllegalArgumentException("初始工具名称不匹配");
                var execution = executeTools(new LlmResponse("", "", List.of(initial), "tool_calls", null));
                calls += execution.executedCount();
                if (execution.cancelled() || deadline.stopped()) return stopped();
            }
            RunMetrics.write(context.runId(), 0, "pre", "elapsedMs", deadline.elapsedMs());
            while (step < context.options().maxSteps()) {
                if (deadline.stopped()) return stopped();
                stepStarted = System.nanoTime();
                emit(new AgentEvent.StepStarted(++step));
                boolean last = step == context.options().maxSteps();
                var definitions = tools.definitions();
                var reply = modelStep.invoke(step, messages, definitions, last && (!definitions.isEmpty() || calls > 0));
                var response = reply.response();
                var usage = response.tokenUsage();
                promptTokens += usage.promptTokens();
                completionTokens += usage.completionTokens();
                cachedTokens += usage.cachedPromptTokens();
                if (deadline.stopped()) return stopped();

                if (response.toolCalls().isEmpty()) {
                    String text = finalText(response);
                    context.recorder().recordMessage(LlmMessage.assistant(text, emptyToNull(response.reasoningContent()), List.of()));
                    var result = finish(AgentRunStatus.COMPLETED, text, null);
                    stepFinished(reply, 0);
                    emit(new AgentEvent.RunCompleted(context.runId(), text, step, promptTokens, completionTokens, cachedTokens));
                    return result;
                }
                if (response.isTruncatedByLength()) {
                    String reason = "模型输出达到最大长度限制，工具调用参数被截断，请增大最大输出 Token 或拆解问题后重试";
                    return failed(RunFailureCode.LLM_ERROR, reason, reason);
                }
                if (last) break;

                var execution = executeTools(response);
                calls += execution.executedCount();
                if (execution.cancelled() || deadline.stopped()) return stopped();
                stepFinished(reply, execution.executedCount());
            }
            if (deadline.stopped()) return stopped();
            String text = "任务执行步数已达到上限（" + step + " 步），请拆解问题或稍后重试。";
            context.recorder().recordMessage(LlmMessage.assistant(text, null, List.of()));
            var result = finish(AgentRunStatus.MAX_STEPS_EXCEEDED, text, text);
            emit(new AgentEvent.RunFailed(context.runId(), RunFailureCode.MAX_STEPS_EXCEEDED, text));
            return result;
        } catch (ModelException ex) {
            if (deadline.stopped()) return stopped();
            String detail = ex.getMessage();
            String message = ex.kind() == ModelException.Kind.RETRYABLE
                    ? "模型服务暂时繁忙，请稍后重试（" + detail + "）" : "模型调用失败：" + detail;
            return failed(RunFailureCode.LLM_ERROR, message, detail);
        } catch (RuntimeException ex) {
            if (deadline.stopped()) return stopped();
            log.error("Agent run failed: runId={}, type={}", context.runId(), ex.getClass().getName());
            String reason = "任务执行异常，请稍后重试";
            return failed(RunFailureCode.INTERNAL_ERROR, reason, reason);
        }
    }

    private ToolExecutionCoordinator.StepExecutionResult executeTools(LlmResponse response) {
        context.recorder().recordMessage(LlmMessage.assistant(emptyToNull(response.text()),
                emptyToNull(response.reasoningContent()), response.toolCalls().stream().map(tools::forHistory).toList()));
        messages.add(LlmMessage.assistant(response.text(), response.reasoningContent(), response.toolCalls()));
        if (step == 0 && RunMetrics.enabled()) {
            RunMetrics.write(context.runId(), step, "initial", "slots", RunMetrics.slots(tools, response.toolCalls()));
        }
        return coordinator.executeStep(context.runId(), step, response.toolCalls(), context.options().toolResultMaxChars(),
                this::emit, deadline.token(), completed -> {
                    var call = completed.call();
                    var result = completed.outcome();
                    context.recorder().recordMessage(LlmMessage.toolResult(call.id(), call.name(),
                            result.historyContent(), result.isError()));
                    messages.add(LlmMessage.toolResult(call.id(), call.name(), result.content(), result.isError()));
                });
    }

    private void stepFinished(ModelStep.Reply reply, int executed) {
        long start = stepStarted;
        stepStarted = 0;
        var usage = reply.response().tokenUsage();
        RunMetrics.write(context.runId(), step, "step", "us", RunMetrics.micros(start), "calls", executed,
                "usage", usage, "compacted", reply.compacted());
        emit(new AgentEvent.StepFinished(step, reply.response().finishReason(), usage.promptTokens(),
                usage.completionTokens(), Math.max(1, TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start)),
                executed, reply.compacted(), usage.cachedPromptTokens()));
    }

    private String finalText(LlmResponse response) {
        String text = response.text();
        if (response.isTruncatedByLength()) {
            emit(new AgentEvent.TextDelta(TRUNCATED));
            return text + TRUNCATED;
        }
        if (text.isBlank() && "content_filter".equalsIgnoreCase(response.finishReason())) {
            emit(new AgentEvent.TextDelta(FILTERED));
            return FILTERED;
        }
        return text;
    }

    private AgentRunResult stopped() {
        boolean timeout = deadline.timedOut();
        String message = timeout ? "任务执行超时，请缩小查询范围重试" : "运行已停止";
        var result = finish(timeout ? AgentRunStatus.TIMEOUT : AgentRunStatus.FAILED, "", message);
        emit(new AgentEvent.RunFailed(context.runId(), timeout ? RunFailureCode.TIMEOUT : RunFailureCode.CANCELLED, message));
        return result;
    }

    private AgentRunResult failed(String code, String message, String detail) {
        var result = finish(AgentRunStatus.FAILED, "", detail);
        emit(new AgentEvent.RunFailed(context.runId(), code, message));
        return result;
    }

    private AgentRunResult finish(AgentRunStatus status, String text, String detail) {
        var result = new AgentRunResult(context.runId(), status, text, step, calls, promptTokens,
                completionTokens, detail, deadline.elapsedMs());
        context.recorder().recordResult(result);
        if (status != AgentRunStatus.COMPLETED && stepStarted != 0) {
            RunMetrics.write(context.runId(), step, "unfinished", "us", RunMetrics.micros(stepStarted));
        }
        RunMetrics.write(context.runId(), step, "result", "status", status, "calls", calls,
                "input", promptTokens, "output", completionTokens, "read", cachedTokens, "durationMs", result.durationMs());
        return result;
    }

    private void emit(AgentEvent event) {
        try {
            listener.onEvent(event);
        } catch (RuntimeException ex) {
            log.debug("Listener failed on {}: {}", event.eventType(), ex.getClass().getSimpleName());
        }
    }

    private static String emptyToNull(String text) {
        return text == null || text.isEmpty() ? null : text;
    }
}
