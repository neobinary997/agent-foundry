package com.agentfoundry.admin.dto;

public record ProviderTestResult(
        boolean success,
        String modelCode,
        String modelType,
        Integer embeddingDimension,
        Long ttftMs,
        long latencyMs,
        String replyPreview,
        Integer promptTokens,
        Integer completionTokens,
        String errorMessage
) {
}
