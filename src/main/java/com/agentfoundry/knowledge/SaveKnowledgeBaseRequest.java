package com.agentfoundry.knowledge;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

import java.time.LocalDateTime;
import java.util.Map;

public record SaveKnowledgeBaseRequest(
        @NotBlank @Size(max = 64) String name,
        @Size(max = 500) String description,
        @NotNull @Min(1) Long embeddingModelId,
        @Min(100) @Max(5000) int chunkSize,
        @Min(0) int chunkOverlap,
        Boolean enabled,
        String chunkStrategy,
        Map<String, Object> chunkConfig,
        LocalDateTime expectedUpdatedAt,
        @Min(0) Long expectedDocumentCount
) {}
