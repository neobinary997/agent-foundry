package com.agentfoundry.runtime.internal;

import com.agentfoundry.runtime.api.AgentEvent;
import com.agentfoundry.runtime.api.AgentEventListener;
import com.agentfoundry.runtime.api.ChatModel;
import com.agentfoundry.runtime.api.ChatRequest;
import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.LlmResponse;
import com.agentfoundry.runtime.api.LlmRole;
import com.agentfoundry.runtime.api.LlmStreamHandler;
import com.agentfoundry.runtime.api.ModelException;
import com.agentfoundry.runtime.api.RunContext;
import com.agentfoundry.runtime.api.RunDeadline;
import com.agentfoundry.runtime.api.ToolChoice;
import com.agentfoundry.runtime.api.ToolDefinition;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CancellationException;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

/** All attempts at one model step share one deadline and stream-visibility guard. */
final class ModelStep {
    private static final Logger log = LoggerFactory.getLogger(ModelStep.class);
    private static final long[] BACKOFF_MS = {500, 1500};
    private static final String FINAL_HINT =
            "\n当前已达到最后一步推理上限，不可再调用工具。请直接基于已有信息总结回答；若有未完成项或缺少的数据，请明确说明。";
    private static final String REMINDER =
            "【系统提示】当前已达到本轮最大推理步数上限，禁止再调用任何工具。请直接基于以上已执行和已获取的结果向用户总结当前进展，并明确说明未完成或可继续的事项。";

    record Reply(LlmResponse response, boolean compacted) {}

    private final ChatModel model;
    private final RunTools registry;
    private final RunContext context;
    private final RunDeadline deadline;
    private final AgentEventListener events;
    private final ContextBudgetManager budget;

    ModelStep(ChatModel model, RunContext context, RunDeadline deadline, AgentEventListener events,
              ContextBudgetManager budget, RunTools registry) {
        this.registry = registry;
        this.model = model;
        this.context = context;
        this.deadline = deadline;
        this.events = events;
        this.budget = budget;
    }

    Reply invoke(int step, List<LlmMessage> messages, List<ToolDefinition> tools, boolean finalize) {
        String system = context.systemPrompt();
        var view = finalize ? withReminder(messages) : messages;
        var choice = finalize && !tools.isEmpty() ? ToolChoice.NONE : ToolChoice.AUTO;
        var stream = new Stream();
        var prepared = budget.prepare(system, tools, view, context.historyMessages().size());
        int retries = 0;
        int attempt = 0;
        while (!deadline.stopped()) {
            var request = new ChatRequest(system, prepared.messages(), tools, context.options().temperature(),
                    context.options().maxTokens(), choice, deadline.deadlineNanos());
            try {
                int history = context.historyMessages().size() - (view.size() - prepared.messages().size());
                var response = measuredAttempt(request, stream, step, ++attempt, prepared, history);
                if (response.isIncompleteStream()) {
                    throw new ModelException(ModelException.Kind.RETRYABLE, "模型流式响应提前中断");
                }
                budget.observeActualPromptTokens(prepared.estimatedPromptTokens(), response.tokenUsage().promptTokens());
                return new Reply(response, prepared.compacted());
            } catch (ModelException ex) {
                if (stream.emitted || deadline.stopped()) throw ex;
                if (ex.kind() != ModelException.Kind.UNSUPPORTED_TOOL_CHOICE && retries >= BACKOFF_MS.length) throw ex;
                switch (ex.kind()) {
                    case FAILED -> throw ex;
                    case RETRY_WITH_DEFAULTS -> retries++;
                    case RETRYABLE -> {
                        long start = System.nanoTime();
                        backoff(BACKOFF_MS[retries++]);
                        RunMetrics.write(context.runId(), step, "backoff", "attempt", attempt, "us", RunMetrics.micros(start));
                    }
                    case UNSUPPORTED_TOOL_CHOICE -> {
                        if (choice != ToolChoice.NONE) throw ex;
                        retries = 0;
                        system = (context.systemPrompt() == null ? "" : context.systemPrompt()) + FINAL_HINT;
                        tools = List.of();
                        choice = ToolChoice.AUTO;
                        prepared = budget.prepare(system, tools, view, context.historyMessages().size());
                    }
                }
            }
        }
        throw new ModelException(ModelException.Kind.FAILED, "模型请求已停止");
    }

    private LlmResponse measuredAttempt(ChatRequest request, Stream stream, int step, int attempt,
                                        ContextBudgetManager.PreparedContext view, int history) {
        if (!RunMetrics.enabled()) return invokeOnce(request, stream);
        stream.admissionUs = null;
        stream.lowEffort = null;
        long start = System.nanoTime();
        LlmResponse response = null;
        String outcome = "EXCEPTION";
        try {
            response = invokeOnce(request, stream);
            outcome = response.isIncompleteStream() ? "INCOMPLETE" : "RETURNED";
            return response;
        } catch (ModelException failure) {
            outcome = failure.kind().name();
            throw failure;
        } finally {
            RunMetrics.attempt(context, registry, step, attempt, start, request, view, history, response, outcome,
                    stream.admissionUs, stream.lowEffort);
        }
    }

    // A custom model may ignore its token. Stop waiting even if the upstream request cannot be aborted.
    private LlmResponse invokeOnce(ChatRequest request, Stream stream) {
        var token = deadline.token();
        var task = new FutureTask<>(() -> model.streamChat(request, stream, token));
        Runnable cancel = () -> task.cancel(true);
        token.onCancel(cancel);
        try {
            if (!token.isCancelled()) Thread.startVirtualThread(task);
            return task.get();
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            token.cancel();
            throw new CancellationException();
        } catch (ExecutionException ex) {
            if (ex.getCause() instanceof Error error) throw error;
            if (ex.getCause() instanceof RuntimeException failure) throw failure;
            throw new IllegalStateException("模型调用异常", ex);
        } finally {
            token.removeOnCancel(cancel);
        }
    }

    private static List<LlmMessage> withReminder(List<LlmMessage> messages) {
        var view = new ArrayList<>(messages);
        String prefix = "";
        if (!view.isEmpty() && view.getLast().role() == LlmRole.USER) {
            var text = view.removeLast().content();
            if (text != null && !text.isBlank()) prefix = text + "\n\n";
        }
        view.add(LlmMessage.user(prefix + REMINDER));
        return view;
    }

    private void backoff(long ms) {
        long until = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(ms);
        while (!deadline.stopped()) {
            long left = until - System.nanoTime();
            if (left <= 0) break;
            try {
                TimeUnit.NANOSECONDS.sleep(Math.min(left, TimeUnit.MILLISECONDS.toNanos(100)));
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                deadline.token().cancel();
                break;
            }
        }
    }

    private final class Stream implements LlmStreamHandler {
        private final long start = System.nanoTime();
        private volatile boolean emitted;
        private boolean reasoning;
        private boolean body;
        private volatile Long admissionUs;
        private volatile Boolean lowEffort;

        @Override
        public void onAdmitted(long waitNanos, boolean low) {
            admissionUs = TimeUnit.NANOSECONDS.toMicros(waitNanos);
            lowEffort = low;
        }

        @Override
        public void onReasoningDelta(String delta) {
            if (delta == null || delta.isEmpty() || deadline.stopped()) return;
            emitted = true;
            if (!reasoning && !delta.isBlank()) {
                reasoning = true;
                log.debug("Model first reasoning: runId={}, durationMs={}", context.runId(),
                        TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start));
            }
            events.onEvent(new AgentEvent.ReasoningDelta(delta));
        }

        @Override
        public void onTextDelta(String delta) {
            if (delta == null || delta.isEmpty() || deadline.stopped()) return;
            emitted = true;
            if (!body && !delta.isBlank()) {
                body = true;
                log.debug("Model first body: runId={}, durationMs={}", context.runId(),
                        TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start));
            }
            events.onEvent(new AgentEvent.TextDelta(delta));
        }
    }
}
