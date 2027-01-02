package com.agentfoundry.runtime.internal;

import com.agentfoundry.runtime.api.AgentEvent;
import com.agentfoundry.runtime.api.AgentEventListener;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.runtime.api.ToolResult;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorCompletionService;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;

/**
 * Coordinates per-step tool execution:
 * - Applies ToolLoopGuard before invoking remote/built-in tools.
 * - Executes contiguous batches of read-only tools concurrently on virtual threads,
 *   while keeping write/unknown tools and stateful built-in tools strictly serial.
 * - Reports completed calls immediately and commits results in original tool-call order.
 */
final class ToolExecutionCoordinator {

    private static final Logger log = LoggerFactory.getLogger(ToolExecutionCoordinator.class);
    private static final int TOOL_PREVIEW_MAX_CHARS = 400;
    static final int MAX_PARALLEL_CALLS = 4;

    private record IndexedOutcome(int index, ToolResult outcome) {}

    record CompletedCall(ToolCall call, ToolResult outcome, boolean executed) {}

    record StepExecutionResult(int executedCount, boolean cancelled) {}

    private final RunTools tools;
    private final ToolLoopGuard loopGuard;

    ToolExecutionCoordinator(RunTools tools, ToolLoopGuard loopGuard) {
        this.tools = tools;
        this.loopGuard = loopGuard;
    }

    StepExecutionResult executeStep(
            long runId,
            int step,
            List<ToolCall> toolCalls,
            int maxResultChars,
            AgentEventListener listener,
            CancellationToken token,
            Consumer<CompletedCall> onCompleted
    ) {
        int executedCount = 0;
        int i = 0;
        while (i < toolCalls.size()) {
            if (token.isCancelled()) {
                return new StepExecutionResult(executedCount, true);
            }
            long start = System.nanoTime();
            if (tools.isParallelReadOnly(toolCalls.get(i))) {
                int end = i + 1;
                while (end < toolCalls.size() && tools.isParallelReadOnly(toolCalls.get(end))) {
                    end++;
                }
                if (end - i > 1) {
                    StepExecutionResult batchResult = executeReadOnlyBatch(
                            runId, step, i, toolCalls.subList(i, end), maxResultChars, listener, token, onCompleted
                    );
                    RunMetrics.write(runId, step, "batch", "first", i, "size", end - i,
                            "us", RunMetrics.micros(start), "cancelled", batchResult.cancelled());
                    executedCount += batchResult.executedCount();
                    if (batchResult.cancelled()) {
                        return new StepExecutionResult(executedCount, true);
                    }
                    i = end;
                    continue;
                }
            }

            ToolCall call = toolCalls.get(i);
            emitStarted(listener, call);
            var blockedReason = loopGuard.checkBeforeExecute(call);
            ToolResult outcome;
            boolean executed;
            if (blockedReason.isPresent()) {
                String blockedMsg = blockedReason.get();
                log.warn("Tool loop guard blocked repeated call: runId={}, step={}, tool={}",
                        runId, step, tools.toolName(call));
                outcome = blockedOutcome(blockedMsg);
                executed = false;
            } else {
                outcome = tools.execute(call, maxResultChars, token);
                if (token.isCancelled()) {
                    RunMetrics.write(runId, step, "batch", "first", i, "size", 1,
                            "us", RunMetrics.micros(start), "cancelled", true);
                    return new StepExecutionResult(executedCount, true);
                }
                executed = true;
                executedCount++;
                loopGuard.recordResult(call, outcome.isError(), outcome.content());
            }
            RunMetrics.finished(runId, step, i, outcome, !executed);
            onCompleted.accept(new CompletedCall(call, outcome, executed));
            emitFinished(listener, call, outcome);
            RunMetrics.write(runId, step, "batch", "first", i, "size", 1,
                    "us", RunMetrics.micros(start), "cancelled", false);
            i++;
        }
        return new StepExecutionResult(executedCount, false);
    }

    private StepExecutionResult executeReadOnlyBatch(
            long runId,
            int step,
            int first,
            List<ToolCall> batch,
            int maxResultChars,
            AgentEventListener listener,
            CancellationToken token,
            Consumer<CompletedCall> onCompleted
    ) {
        Map<String, Integer> plannedSameCalls = new HashMap<>();
        List<String> blockedReasons = new ArrayList<>(batch.size());
        for (ToolCall call : batch) {
            emitStarted(listener, call);
            String sigKey = loopGuard.signatureKey(call);
            int inFlight = plannedSameCalls.getOrDefault(sigKey, 0);
            var blocked = loopGuard.checkBeforeExecute(call, inFlight);
            if (blocked.isPresent()) {
                log.warn("Tool loop guard blocked repeated call: runId={}, step={}, tool={}",
                        runId, step, tools.toolName(call));
                blockedReasons.add(blocked.get());
            } else {
                blockedReasons.add(null);
                plannedSameCalls.put(sigKey, inFlight + 1);
            }
        }

        var outcomes = new ToolResult[batch.size()];
        var pending = new ArrayList<Future<IndexedOutcome>>(MAX_PARALLEL_CALLS);
        try (ExecutorService pool = Executors.newVirtualThreadPerTaskExecutor()) {
            var completions = new ExecutorCompletionService<IndexedOutcome>(pool);
            int next = 0;
            try {
                while (next < batch.size() || !pending.isEmpty()) {
                    if (token.isCancelled()) return new StepExecutionResult(0, true);
                    while (next < batch.size() && pending.size() < MAX_PARALLEL_CALLS && !token.isCancelled()) {
                        int index = next++;
                        ToolCall call = batch.get(index);
                        String blocked = blockedReasons.get(index);
                        if (blocked != null) {
                            outcomes[index] = blockedOutcome(blocked);
                            RunMetrics.finished(runId, step, first + index, outcomes[index], true);
                            emitFinished(listener, call, outcomes[index]);
                        } else {
                            pending.add(completions.submit(() ->
                                    new IndexedOutcome(index, tools.execute(call, maxResultChars, token))));
                        }
                    }
                    if (pending.isEmpty()) continue;
                    var finished = completions.poll(100, TimeUnit.MILLISECONDS);
                    if (finished == null || token.isCancelled()) continue;
                    pending.remove(finished);
                    var result = finished.get();
                    outcomes[result.index()] = result.outcome();
                    RunMetrics.finished(runId, step, first + result.index(), result.outcome(), false);
                    emitFinished(listener, batch.get(result.index()), result.outcome());
                }
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                return new StepExecutionResult(0, true);
            } catch (ExecutionException ex) {
                if (token.isCancelled()) return new StepExecutionResult(0, true);
                if (ex.getCause() instanceof RuntimeException cause) throw cause;
                throw new IllegalStateException("Parallel tool execution failed", ex.getCause());
            } finally {
                pending.forEach(future -> future.cancel(true));
            }

            if (token.isCancelled()) return new StepExecutionResult(0, true);
            int executedCount = 0;
            for (int idx = 0; idx < batch.size(); idx++) {
                ToolCall call = batch.get(idx);
                ToolResult outcome = outcomes[idx];
                boolean executed = blockedReasons.get(idx) == null;
                if (executed) {
                    executedCount++;
                    loopGuard.recordResult(call, outcome.isError(), outcome.content());
                }
                if (token.isCancelled()) return new StepExecutionResult(executedCount, true);
                onCompleted.accept(new CompletedCall(call, outcome, executed));
            }
            return new StepExecutionResult(executedCount, false);
        }
    }

    private void emitStarted(AgentEventListener listener, ToolCall call) {
        safeEmit(listener, new AgentEvent.ToolCallStarted(
                call.id(),
                tools.toolName(call),
                tools.displayName(call),
                tools.forHistory(call).argumentsJson()
        ));
    }

    private void emitFinished(AgentEventListener listener, ToolCall call, ToolResult outcome) {
        safeEmit(listener, new AgentEvent.ToolCallFinished(
                call.id(),
                tools.displayName(call),
                outcome.isError(),
                outcome.durationMs(),
                buildPreview(outcome.preview())
        ));
    }

    private static ToolResult blockedOutcome(String message) {
        return new ToolResult(true, message, 0L);
    }

    private static void safeEmit(AgentEventListener listener, AgentEvent event) {
        try {
            listener.onEvent(event);
        } catch (RuntimeException ex) {
            log.debug("AgentEventListener threw exception on {}: {}", event.eventType(), ex.getClass().getSimpleName());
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
}
