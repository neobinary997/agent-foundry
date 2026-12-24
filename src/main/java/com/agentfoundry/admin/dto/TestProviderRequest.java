package com.agentfoundry.admin.dto;

public record TestProviderRequest(
        Long modelId,
        String modelCode,
        String modelType
) {
}
