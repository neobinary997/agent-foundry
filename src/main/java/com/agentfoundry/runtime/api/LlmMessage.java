package com.agentfoundry.runtime.api;

import java.util.List;

public record LlmMessage(
        LlmRole role,
        String content,
        String reasoningContent,
        List<ToolCall> toolCalls,
        String toolCallId,
        String toolName,
        boolean isToolError
) {
    public LlmMessage {
        toolCalls = toolCalls == null ? List.of() : List.copyOf(toolCalls);
    }

    public static LlmMessage user(String content) {
        return new LlmMessage(LlmRole.USER, content, null, List.of(), null, null, false);
    }

    public static LlmMessage assistant(String content, String reasoningContent, List<ToolCall> toolCalls) {
        return new LlmMessage(LlmRole.ASSISTANT, content, reasoningContent, toolCalls, null, null, false);
    }

    public static LlmMessage toolResult(String toolCallId, String toolName, String content, boolean isError) {
        return new LlmMessage(LlmRole.TOOL, content, null, List.of(), toolCallId, toolName, isError);
    }
}
