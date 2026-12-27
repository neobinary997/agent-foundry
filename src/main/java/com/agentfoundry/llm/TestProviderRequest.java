package com.agentfoundry.llm;

public record TestProviderRequest(
        Long modelId,
        String modelCode,
        String modelType
) {
}
