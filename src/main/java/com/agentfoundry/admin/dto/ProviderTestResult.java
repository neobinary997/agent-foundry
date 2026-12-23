package com.agentfoundry.admin.dto;

public record ProviderTestResult(
        boolean success,
        String modelCode,
        Long ttftMs,
        long latencyMs,
        String replyPreview,
        Integer promptTokens,
        Integer completionTokens,
        String errorMessage
) {
}
