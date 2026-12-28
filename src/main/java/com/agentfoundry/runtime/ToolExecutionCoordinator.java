package com.agentfoundry.runtime;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.mcp.ToolExecutionResult;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.function.Consumer;

/**
 * Coordinates per-step tool execution:
 * - Applies ToolLoopGuard before invoking remote/built-in tools.
 * - Executes contiguous batches of read-only MCP tools concurrently on virtual threads,
 *   while keeping write/unknown tools and stateful built-in tools strictly serial.
 * - Preserves deterministic original tool-call ordering when reporting results and events.
 */
final class ToolExecutionCoordinator {

    private static final Logger log = LoggerFactory.getLogger(ToolExecutionCoordinator.class);
    private static final int TOOL_PREVIEW_MAX_CHARS = 400;

    record CompletedCall(ToolCall call, RunTools.Outcome outcome, boolean executed) {}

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
            if (tools.isParallelReadOnly(toolCalls.get(i))) {
                int end = i + 1;
                while (end < toolCalls.size() && tools.isParallelReadOnly(toolCalls.get(end))) {
                    end++;
                }
                if (end - i > 1) {
                    StepExecutionResult batchResult = executeReadOnlyBatch(
                            runId, step, toolCalls.subList(i, end), maxResultChars, listener, token, onCompleted
                    );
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
            RunTools.Outcome outcome;
            boolean executed;
            if (blockedReason.isPresent()) {
                String blockedMsg = blockedReason.get();
                log.warn("Tool loop guard blocked repeated call: runId={}, step={}, tool={}",
                        runId, step, tools.toolName(call));
                outcome = blockedOutcome(call, blockedMsg);
                executed = false;
            } else {
                outcome = tools.execute(call, maxResultChars, token);
                if (token.isCancelled()) {
                    return new StepExecutionResult(executedCount, true);
                }
                executed = true;
                executedCount++;
                loopGuard.recordResult(call, outcome.result().isError(), outcome.result().content());
            }
            finishCall(call, outcome, executed, listener, onCompleted);
            i++;
        }
        return new StepExecutionResult(executedCount, false);
    }

    private StepExecutionResult executeReadOnlyBatch(
            long runId,
            int step,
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

        List<Future<RunTools.Outcome>> futures = new ArrayList<>(batch.size());
        try (ExecutorService pool = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int idx = 0; idx < batch.size(); idx++) {
                if (blockedReasons.get(idx) != null) {
                    futures.add(null);
                } else {
                    ToolCall call = batch.get(idx);
                    futures.add(pool.submit(() -> tools.execute(call, maxResultChars, token)));
                }
            }

            List<RunTools.Outcome> outcomes = new ArrayList<>(batch.size());
            for (int idx = 0; idx < batch.size(); idx++) {
                String blockedMsg = blockedReasons.get(idx);
                if (blockedMsg != null) {
                    outcomes.add(blockedOutcome(batch.get(idx), blockedMsg));
                    continue;
                }
                try {
                    outcomes.add(futures.get(idx).get());
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                    cancelPending(futures);
                    return new StepExecutionResult(0, true);
                } catch (ExecutionException ex) {
                    if (token.isCancelled()) {
                        cancelPending(futures);
                        return new StepExecutionResult(0, true);
                    }
                    Throwable cause = ex.getCause();
                    if (cause instanceof RuntimeException runtimeEx) {
                        cancelPending(futures);
                        throw runtimeEx;
                    }
                    cancelPending(futures);
                    throw new IllegalStateException("Parallel tool execution failed", cause);
                }
            }

            if (token.isCancelled()) {
                return new StepExecutionResult(0, true);
            }

            int executedCount = 0;
            for (int idx = 0; idx < batch.size(); idx++) {
                ToolCall call = batch.get(idx);
                RunTools.Outcome outcome = outcomes.get(idx);
                boolean executed = blockedReasons.get(idx) == null;
                if (executed) {
                    executedCount++;
                    loopGuard.recordResult(call, outcome.result().isError(), outcome.result().content());
                }
                finishCall(call, outcome, executed, listener, onCompleted);
            }
            return new StepExecutionResult(executedCount, false);
        }
    }

    private void emitStarted(AgentEventListener listener, ToolCall call) {
        safeEmit(listener, new AgentEvent.ToolCallStarted(
                call.id(),
                tools.toolName(call),
                tools.displayName(call),
                RunTools.forHistory(call).argumentsJson()
        ));
    }

    private void finishCall(
            ToolCall call,
            RunTools.Outcome outcome,
            boolean executed,
            AgentEventListener listener,
            Consumer<CompletedCall> onCompleted
    ) {
        onCompleted.accept(new CompletedCall(call, outcome, executed));
        var toolResult = outcome.result();
        safeEmit(listener, new AgentEvent.ToolCallFinished(
                call.id(),
                toolResult.displayName(),
                toolResult.isError(),
                toolResult.durationMs(),
                buildPreview(outcome.historyContent())
        ));
    }

    private RunTools.Outcome blockedOutcome(ToolCall call, String message) {
        return new RunTools.Outcome(
                new ToolExecutionResult(true, message, 0L, tools.displayName(call)),
                message
        );
    }

    private static void cancelPending(List<Future<RunTools.Outcome>> futures) {
        for (Future<RunTools.Outcome> future : futures) {
            if (future != null && !future.isDone()) {
                future.cancel(true);
            }
        }
    }

    private static void safeEmit(AgentEventListener listener, AgentEvent event) {
        try {
            listener.onEvent(event);
        } catch (RuntimeException ex) {
            log.debug("AgentEventListener threw exception on {}: {}", event.eventType(), ex.getMessage());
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
