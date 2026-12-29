package com.agentfoundry.session;

import com.agentfoundry.runtime.api.ToolCall;

import java.time.LocalDateTime;
import java.util.List;

public record ChatMessageView(
        Long id,
        Long sessionId,
        Long runId,
        String role,
        String senderName,
        String content,
        String reasoningContent,
        List<ToolCall> toolCalls,
        String toolCallId,
        String toolName,
        boolean isToolError,
        LocalDateTime createdAt
) {
}
