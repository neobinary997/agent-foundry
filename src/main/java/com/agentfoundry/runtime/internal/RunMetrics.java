package com.agentfoundry.runtime.internal;

import com.agentfoundry.runtime.api.ChatRequest;
import com.agentfoundry.runtime.api.LlmResponse;
import com.agentfoundry.runtime.api.LlmRole;
import com.agentfoundry.runtime.api.RunContext;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.runtime.api.ToolResult;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import tools.jackson.databind.ObjectMapper;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

import static com.agentfoundry.runtime.internal.ContextBudgetManager.estimateMessageTokens;
import static com.agentfoundry.runtime.internal.ContextBudgetManager.estimateTextTokens;

/** Dedicated opt-in diagnostic stream. Never serialize a request, event, provider ID, name or error. */
final class RunMetrics {
    private static final Logger LOG = LoggerFactory.getLogger("run.metrics");
    private static final ObjectMapper JSON = new ObjectMapper();

    private RunMetrics() {}

    static boolean enabled() {
        return LOG.isDebugEnabled();
    }

    static long micros(long start) {
        return TimeUnit.NANOSECONDS.toMicros(System.nanoTime() - start);
    }

    static void write(long run, int step, String kind, Object... fields) {
        if (!enabled()) return;
        try {
            var row = new LinkedHashMap<String, Object>();
            row.put("run", run);
            row.put("step", step);
            row.put("kind", kind);
            for (int i = 0; i < fields.length; i += 2) row.put((String) fields[i], fields[i + 1]);
            LOG.debug("RUN_METRIC {}", JSON.writeValueAsString(row));
        } catch (RuntimeException ignored) {
            // A diagnostic failure cannot fail a run or trigger a retry.
        }
    }

    static void attempt(RunContext context, RunTools tools, int step, int attempt, long start, ChatRequest request,
                        ContextBudgetManager.PreparedContext view, int history, LlmResponse reply,
                        String outcome, Long admissionUs, Boolean lowEffort) {
        if (!enabled()) return;
        long elapsed = micros(start);
        try {
            var parts = estimates(context, tools, request, history);
            int total = parts.values().stream().mapToInt(Integer::intValue).sum();
            var usage = reply == null ? null : reply.reportedUsage();
            write(context.runId(), step, "attempt", "attempt", attempt, "us", elapsed, "admissionUs", admissionUs,
                    "lowEffort", lowEffort, "choice", request.toolChoice(), "outcome", outcome,
                    "compacted", view.compacted(), "masked", view.maskedToolResults(), "dropped", view.droppedHistoryTurns(),
                    "messages", request.messages().size(), "tools", request.tools().size(), "estimate", parts,
                    "calibrated", view.estimatedPromptTokens(), "reported", usage,
                    "normalized", reply == null ? null : reply.tokenUsage(),
                    "residual", usage == null || usage.input() == null ? null : reply.tokenUsage().promptTokens() - total,
                    "slots", reply == null ? null : slots(tools, reply.toolCalls()));
        } catch (RuntimeException ignored) {
            write(context.runId(), step, "measurement_failed", "attempt", attempt);
        }
    }

    // The prepared view only removes a prefix of history. Use positions, never text equality.
    private static Map<String, Integer> estimates(RunContext context, RunTools tools, ChatRequest request, int history) {
        var parts = new LinkedHashMap<String, Integer>();
        int end = context.systemPrompt() == null ? 0 : context.systemPrompt().length();
        int catalog = context.catalogChars() == 0 ? 0 :
                estimateTextTokens(context.systemPrompt().substring(end - context.catalogChars()));
        parts.put("system", estimateTextTokens(request.systemPrompt()) - catalog);
        parts.put("catalog", catalog);
        parts.put("schema", request.tools().isEmpty() ? 0 : estimateTextTokens(JSON.writeValueAsString(request.tools())));
        parts.put("framing", 12);
        for (int i = 0; i < request.messages().size(); i++) {
            var message = request.messages().get(i);
            int cost = estimateMessageTokens(message);
            String part = "current";
            if (i < history) {
                part = "history";
            } else if (i == history && context.referenceChars() > 0) {
                int references = estimateTextTokens(message.content().substring(0, context.referenceChars()));
                parts.put("references", references);
                cost -= references;
            } else if (message.role() == LlmRole.TOOL) {
                part = "result" + tools.slot(message.toolName());
            }
            parts.merge(part, cost, Integer::sum);
        }
        return parts;
    }

    static List<Integer> slots(RunTools tools, List<ToolCall> calls) {
        return calls.stream().map(call -> tools.slot(call.name())).toList();
    }

    static void finished(long run, int step, int index, ToolResult result, boolean blocked) {
        if (!enabled()) return;
        write(run, step, "tool", "index", index, "blocked", blocked, "invoked", blocked ? Boolean.FALSE : result.invoked(),
                "error", result.isError(),
                "durationMs", result.durationMs(), "modelChars", result.content().length(),
                "historyChars", result.historyContent().length(), "truncated", result.truncated());
    }
}
