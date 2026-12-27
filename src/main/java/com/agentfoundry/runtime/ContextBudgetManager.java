package com.agentfoundry.runtime;

import com.agentfoundry.gateway.LlmMessage;
import com.agentfoundry.gateway.LlmRole;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.gateway.ToolDefinition;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.List;

/**
 * Per-run context window budget manager that keeps prompt prefixes untouched while safely within budget,
 * and progressively compacts the working message view (never mutating persisted DB history) when approaching limits:
 * 1. Observation masking for older tool outputs (preserving the most recent tool step raw);
 * 2. Dropping oldest complete prior conversation turns while keeping message pairing valid;
 * 3. Emergency shrink of oversized current-step tool outputs only when still above hard input budget.
 */
final class ContextBudgetManager {

    private static final int DEFAULT_RESERVED_OUTPUT_TOKENS = 4096;
    private static final double SOFT_BUDGET_RATIO = 0.75;
    private static final double TARGET_BUDGET_RATIO = 0.65;
    private static final int MASK_MIN_CHARS = 400;
    private static final int MASK_PREVIEW_CHARS = 180;
    private static final int EMERGENCY_MIN_TOOL_CHARS = 256;
    private static final double MIN_CALIBRATION_FACTOR = 0.5;
    private static final double MAX_CALIBRATION_FACTOR = 2.5;

    record PreparedContext(
            List<LlmMessage> messages,
            int estimatedPromptTokens,
            boolean compacted,
            int maskedToolResults,
            int droppedHistoryTurns
    ) {}

    private final ObjectMapper objectMapper;
    private final int inputBudgetTokens;
    private final int softLimitTokens;
    private final int targetLimitTokens;
    private double calibrationFactor = 1.0;
    private boolean calibrated;

    ContextBudgetManager(int contextWindow, Integer maxOutputTokens, ObjectMapper objectMapper) {
        this.objectMapper = objectMapper;
        int window = contextWindow > 0 ? contextWindow : ModelEndpoint.DEFAULT_CONTEXT_WINDOW;
        int reservedOutput = (maxOutputTokens != null && maxOutputTokens > 0)
                ? Math.min(maxOutputTokens, window / 2)
                : Math.min(DEFAULT_RESERVED_OUTPUT_TOKENS, window / 4);
        this.inputBudgetTokens = Math.max(256, window - reservedOutput);
        this.softLimitTokens = Math.max(128, (int) (inputBudgetTokens * SOFT_BUDGET_RATIO));
        this.targetLimitTokens = Math.max(128, (int) (inputBudgetTokens * TARGET_BUDGET_RATIO));
    }

    int inputBudgetTokens() {
        return inputBudgetTokens;
    }

    int softLimitTokens() {
        return softLimitTokens;
    }

    void observeActualPromptTokens(int estimatedPromptTokens, int actualPromptTokens) {
        if (estimatedPromptTokens <= 0 || actualPromptTokens <= 0) {
            return;
        }
        double rawEstimated = estimatedPromptTokens / calibrationFactor;
        if (rawEstimated <= 0.0) {
            return;
        }
        double measured = clamp(actualPromptTokens / rawEstimated, MIN_CALIBRATION_FACTOR, MAX_CALIBRATION_FACTOR);
        if (!calibrated) {
            calibrationFactor = measured;
            calibrated = true;
        } else {
            calibrationFactor = clamp(0.7 * measured + 0.3 * calibrationFactor, MIN_CALIBRATION_FACTOR, MAX_CALIBRATION_FACTOR);
        }
    }

    PreparedContext prepare(
            String systemPrompt,
            List<ToolDefinition> tools,
            List<LlmMessage> workingMessages,
            int currentTurnStartIndex
    ) {
        int safeTurnStart = Math.max(0, Math.min(currentTurnStartIndex, workingMessages.size()));
        int fixedTokens = estimateFixedTokens(systemPrompt, tools);
        int rawEstimate = fixedTokens + estimateMessagesTokens(workingMessages);
        int calibratedEstimate = applyCalibration(rawEstimate);

        if (calibratedEstimate <= softLimitTokens) {
            return new PreparedContext(List.copyOf(workingMessages), calibratedEstimate, false, 0, 0);
        }

        List<LlmMessage> working = new ArrayList<>(workingMessages);
        int maskedCount = 0;
        int droppedTurns = 0;

        // Stage 1: Observation masking on cold TOOL results (prior turns + current turn before latest tool group)
        int latestProtectedToolStart = findLatestToolGroupStart(working, safeTurnStart);
        for (int i = 0; i < working.size(); i++) {
            if (applyCalibration(fixedTokens + estimateMessagesTokens(working)) <= targetLimitTokens) {
                break;
            }
            if (i >= latestProtectedToolStart) {
                continue;
            }
            LlmMessage msg = working.get(i);
            if (msg.role() == LlmRole.TOOL && msg.content() != null && msg.content().length() > MASK_MIN_CHARS) {
                working.set(i, maskToolMessage(msg));
                maskedCount++;
            }
        }

        // Stage 2: Drop oldest complete history turns (strictly before currentTurnStartIndex)
        int historyBoundary = safeTurnStart;
        while (historyBoundary > 0
                && applyCalibration(fixedTokens + estimateMessagesTokens(working)) > targetLimitTokens) {
            int nextTurnStart = findNextHistoryTurnStart(working, historyBoundary);
            working.subList(0, nextTurnStart).clear();
            historyBoundary -= nextTurnStart;
            droppedTurns++;
        }

        // Stage 3: Emergency shrink of remaining oversized TOOL results if still above hard input budget
        int currentEstimate = applyCalibration(fixedTokens + estimateMessagesTokens(working));
        if (currentEstimate > inputBudgetTokens) {
            int excessTokens = currentEstimate - targetLimitTokens;
            List<Integer> toolIndices = new ArrayList<>();
            int totalToolChars = 0;
            for (int i = 0; i < working.size(); i++) {
                LlmMessage msg = working.get(i);
                if (msg.role() == LlmRole.TOOL && msg.content() != null && msg.content().length() > EMERGENCY_MIN_TOOL_CHARS) {
                    toolIndices.add(i);
                    totalToolChars += msg.content().length();
                }
            }
            if (!toolIndices.isEmpty() && totalToolChars > 0) {
                int excessChars = (int) Math.ceil(excessTokens * 2.5);
                int targetTotalToolChars = Math.max(
                        toolIndices.size() * EMERGENCY_MIN_TOOL_CHARS,
                        totalToolChars - excessChars
                );
                double keepRatio = Math.min(1.0, (double) targetTotalToolChars / totalToolChars);
                for (int idx : toolIndices) {
                    LlmMessage msg = working.get(idx);
                    int maxLen = Math.max(EMERGENCY_MIN_TOOL_CHARS, (int) (msg.content().length() * keepRatio));
                    if (msg.content().length() > maxLen) {
                        working.set(idx, shrinkEmergencyToolMessage(msg, maxLen));
                        maskedCount++;
                    }
                }
            }
        }

        int finalEstimate = applyCalibration(fixedTokens + estimateMessagesTokens(working));
        boolean compacted = maskedCount > 0 || droppedTurns > 0;
        return new PreparedContext(List.copyOf(working), finalEstimate, compacted, maskedCount, droppedTurns);
    }

    private static int findLatestToolGroupStart(List<LlmMessage> messages, int currentTurnStart) {
        int i = messages.size() - 1;
        while (i >= currentTurnStart && messages.get(i).role() != LlmRole.TOOL) {
            i--;
        }
        if (i < currentTurnStart) {
            return messages.size();
        }
        while (i > currentTurnStart && messages.get(i - 1).role() == LlmRole.TOOL) {
            i--;
        }
        return i;
    }

    private static int findNextHistoryTurnStart(List<LlmMessage> messages, int historyBoundary) {
        for (int i = 1; i < historyBoundary; i++) {
            if (messages.get(i).role() == LlmRole.USER) {
                return i;
            }
        }
        return historyBoundary;
    }

    private static LlmMessage maskToolMessage(LlmMessage msg) {
        String content = msg.content();
        String toolLabel = (msg.toolName() == null || msg.toolName().isBlank()) ? "tool" : msg.toolName();
        String masked;
        if (RunTools.isKnowledgeSearch(toolLabel)) {
            masked = "[已折叠较早的知识库检索结果，原长 " + content.length()
                    + " 字符。请复用此前已提取的结论，或换角度重新检索]";
        } else {
            String preview = safeHead(content, MASK_PREVIEW_CHARS).replace('\n', ' ').trim();
            masked = "[已折叠较早的工具输出（" + toolLabel + "，原长 " + content.length()
                    + " 字符）；开头预览：" + preview + "...；如仍需完整内容可重新调用]";
        }
        return LlmMessage.toolResult(msg.toolCallId(), msg.toolName(), masked, msg.isToolError());
    }

    private static LlmMessage shrinkEmergencyToolMessage(LlmMessage msg, int maxChars) {
        String content = msg.content();
        int headLen = Math.max(64, (int) (maxChars * 0.65));
        int tailLen = Math.max(32, maxChars - headLen);
        String head = safeHead(content, headLen);
        int tailStart = Math.max(head.length(), content.length() - tailLen);
        if (tailStart < content.length() && Character.isLowSurrogate(content.charAt(tailStart))) {
            tailStart++;
        }
        String shrunk;
        if (tailStart > head.length()) {
            shrunk = head
                    + "\n...[上下文接近上限，已临时压缩中间 " + (tailStart - head.length()) + " 字符]...\n"
                    + content.substring(tailStart);
        } else {
            shrunk = head + "\n...[上下文接近上限，已临时截断]";
        }
        return LlmMessage.toolResult(msg.toolCallId(), msg.toolName(), shrunk, msg.isToolError());
    }

    private int estimateFixedTokens(String systemPrompt, List<ToolDefinition> tools) {
        int tokens = 12 + estimateTextTokens(systemPrompt);
        if (tools != null && !tools.isEmpty()) {
            try {
                tokens += estimateTextTokens(objectMapper.writeValueAsString(tools));
            } catch (RuntimeException ex) {
                for (ToolDefinition tool : tools) {
                    tokens += 24 + estimateTextTokens(tool.name()) + estimateTextTokens(tool.description());
                }
            }
        }
        return tokens;
    }

    private int estimateMessagesTokens(List<LlmMessage> messages) {
        int tokens = 0;
        for (LlmMessage msg : messages) {
            tokens += 6;
            tokens += estimateTextTokens(msg.content());
            if (msg.toolName() != null) {
                tokens += estimateTextTokens(msg.toolName());
            }
            if (msg.toolCalls() != null && !msg.toolCalls().isEmpty()) {
                for (ToolCall tc : msg.toolCalls()) {
                    tokens += 8;
                    tokens += estimateTextTokens(tc.name());
                    tokens += estimateTextTokens(tc.argumentsJson());
                }
            }
        }
        return tokens;
    }

    static int estimateTextTokens(String text) {
        if (text == null || text.isEmpty()) {
            return 0;
        }
        int asciiChars = 0;
        int nonAsciiChars = 0;
        for (int i = 0; i < text.length(); i++) {
            if (text.charAt(i) < 128) {
                asciiChars++;
            } else {
                nonAsciiChars++;
            }
        }
        // ~3.6 ASCII chars per token, ~1.4 CJK/non-ASCII chars per token
        return (int) Math.ceil(asciiChars / 3.6 + nonAsciiChars * 0.72);
    }

    private int applyCalibration(int rawTokens) {
        return Math.max(1, (int) Math.ceil(rawTokens * calibrationFactor));
    }

    private static String safeHead(String text, int maxChars) {
        if (text.length() <= maxChars) {
            return text;
        }
        int cut = maxChars;
        if (cut > 0 && Character.isHighSurrogate(text.charAt(cut - 1))) {
            cut--;
        }
        return text.substring(0, cut);
    }

    private static double clamp(double value, double min, double max) {
        return Math.max(min, Math.min(max, value));
    }
}
