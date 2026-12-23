package com.agentfoundry.admin.dto;

import com.agentfoundry.persistence.entity.LlmProviderEntity;

import java.time.LocalDateTime;

public record ProviderView(
        Long id,
        String name,
        String protocol,
        String baseUrl,
        String apiKeyMasked,
        boolean hasApiKey,
        boolean hasExtraHeaders,
        int timeoutSeconds,
        boolean enabled,
        String remark,
        int modelCount,
        LocalDateTime createdAt,
        LocalDateTime updatedAt
) {
    public static ProviderView from(LlmProviderEntity entity) {
        return new ProviderView(
                entity.getId(),
                entity.getName(),
                entity.getProtocol(),
                entity.getBaseUrl(),
                entity.getApiKeyMasked(),
                entity.getApiKeyEncrypted() != null && !entity.getApiKeyEncrypted().isBlank(),
                entity.getExtraHeadersEnc() != null && !entity.getExtraHeadersEnc().isBlank(),
                entity.getTimeoutSeconds() != null ? entity.getTimeoutSeconds() : 120,
                Boolean.TRUE.equals(entity.getEnabled()),
                entity.getRemark(),
                entity.getModelCount() != null ? entity.getModelCount() : 0,
                entity.getCreatedAt(),
                entity.getUpdatedAt()
        );
    }
}
