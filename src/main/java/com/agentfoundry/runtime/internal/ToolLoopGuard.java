package com.agentfoundry.runtime.internal;

import com.agentfoundry.runtime.api.ToolCall;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.node.ArrayNode;
import tools.jackson.databind.node.ObjectNode;

import java.util.HashMap;
import java.util.Map;
import java.util.Optional;
import java.util.TreeMap;

/**
 * Per-run circuit breaker that detects repeated identical tool invocations
 * and consecutive tool failures before the loop burns remaining steps.
 * Legitimate polling calls whose non-error output visibly progresses across steps
 * are granted a higher ceiling than stagnant repeated calls.
 */
final class ToolLoopGuard {

    static final int MAX_IDENTICAL_EXECUTIONS = 2;
    static final int MAX_PROGRESSING_IDENTICAL_EXECUTIONS = 6;
    static final int MAX_CONSECUTIVE_TOOL_FAILURES = 3;

    private static final String REPEATED_CALL_MESSAGE =
            "检测到同一工具以相同参数重复调用多次，已跳过执行。请直接使用已有结果，或更换参数/思路后再继续。";
    private static final String REPEATED_ERROR_MESSAGE =
            "该工具已连续多次调用失败，已暂停继续重试。请修正思路、改用其他工具，或直接向用户说明失败原因。";

    private record CallSignature(String toolName, String canonicalArguments) {}

    private static final class SignatureStats {
        int totalExecutions;
        int stagnantExecutions;
        String lastSuccessContent;
    }

    private final ObjectMapper objectMapper;
    private final Map<CallSignature, SignatureStats> executedStats = new HashMap<>();
    private final Map<String, Integer> consecutiveFailures = new HashMap<>();

    ToolLoopGuard(ObjectMapper objectMapper) {
        this.objectMapper = objectMapper;
    }

    Optional<String> checkBeforeExecute(ToolCall call) {
        return checkBeforeExecute(call, 0);
    }

    Optional<String> checkBeforeExecute(ToolCall call, int inFlightSameCalls) {
        String toolName = safeName(call);
        if (consecutiveFailures.getOrDefault(toolName, 0) >= MAX_CONSECUTIVE_TOOL_FAILURES) {
            return Optional.of(REPEATED_ERROR_MESSAGE);
        }
        CallSignature signature = signatureOf(call);
        SignatureStats stats = executedStats.get(signature);
        int inFlight = Math.max(0, inFlightSameCalls);
        int total = stats != null ? stats.totalExecutions : 0;
        int stagnant = stats != null ? stats.stagnantExecutions : 0;

        if (inFlight > 0) {
            // Multiple identical calls in the same step cannot observe progress from each other.
            if (total + inFlight >= MAX_IDENTICAL_EXECUTIONS) {
                return Optional.of(REPEATED_CALL_MESSAGE);
            }
            return Optional.empty();
        }
        if (stagnant >= MAX_IDENTICAL_EXECUTIONS || total >= MAX_PROGRESSING_IDENTICAL_EXECUTIONS) {
            return Optional.of(REPEATED_CALL_MESSAGE);
        }
        return Optional.empty();
    }

    String signatureKey(ToolCall call) {
        CallSignature sig = signatureOf(call);
        return sig.toolName() + "\u0000" + sig.canonicalArguments();
    }

    void recordResult(ToolCall call, boolean isError) {
        recordResult(call, isError, null);
    }

    void recordResult(ToolCall call, boolean isError, String resultContent) {
        String toolName = safeName(call);
        CallSignature signature = signatureOf(call);
        SignatureStats stats = executedStats.computeIfAbsent(signature, ignored -> new SignatureStats());
        stats.totalExecutions++;
        String normalizedContent = resultContent != null ? resultContent.trim() : null;
        if (!isError
                && normalizedContent != null
                && stats.lastSuccessContent != null
                && !normalizedContent.equals(stats.lastSuccessContent)) {
            // Output changed compared to the previous identical call (e.g. async status poll advancing).
            stats.stagnantExecutions = 1;
            stats.lastSuccessContent = normalizedContent;
        } else {
            stats.stagnantExecutions++;
            if (!isError && normalizedContent != null) {
                stats.lastSuccessContent = normalizedContent;
            }
        }
        if (isError) {
            consecutiveFailures.merge(toolName, 1, Integer::sum);
        } else {
            consecutiveFailures.remove(toolName);
        }
    }

    private CallSignature signatureOf(ToolCall call) {
        return new CallSignature(safeName(call), canonicalizeArguments(call != null ? call.argumentsJson() : null));
    }

    private String canonicalizeArguments(String rawJson) {
        if (rawJson == null || rawJson.isBlank()) {
            return "{}";
        }
        try {
            JsonNode parsed = objectMapper.readTree(rawJson);
            JsonNode normalized = sortKeys(parsed);
            return objectMapper.writeValueAsString(normalized);
        } catch (RuntimeException ex) {
            return rawJson.trim();
        }
    }

    private JsonNode sortKeys(JsonNode node) {
        if (node == null || node.isValueNode() || node.isNull()) {
            return node;
        }
        if (node.isObject()) {
            TreeMap<String, JsonNode> sorted = new TreeMap<>();
            node.properties().forEach(entry -> sorted.put(entry.getKey(), sortKeys(entry.getValue())));
            ObjectNode out = objectMapper.createObjectNode();
            sorted.forEach(out::set);
            return out;
        }
        if (node.isArray()) {
            ArrayNode out = objectMapper.createArrayNode();
            for (JsonNode element : node) {
                out.add(sortKeys(element));
            }
            return out;
        }
        return node;
    }

    private static String safeName(ToolCall call) {
        return call != null && call.name() != null ? call.name() : "";
    }
}
