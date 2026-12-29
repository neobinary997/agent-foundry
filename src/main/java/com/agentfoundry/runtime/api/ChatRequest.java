package com.agentfoundry.runtime.api;

import java.math.BigDecimal;
import java.util.List;

/** The request deadline uses the System.nanoTime time base, including admission waits. */
public record ChatRequest(String systemPrompt, List<LlmMessage> messages, List<ToolDefinition> tools,
                          BigDecimal temperature, Integer maxTokens, ToolChoice toolChoice, long deadlineNanos) {
    public ChatRequest {
        messages = List.copyOf(messages);
        tools = List.copyOf(tools);
    }
}
