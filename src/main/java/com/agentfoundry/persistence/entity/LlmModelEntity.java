package com.agentfoundry.persistence.entity;

import java.time.LocalDateTime;

public class LlmModelEntity {

    private Long id;
    private Long providerId;
    private String modelCode;
    private String modelType = "CHAT";
    private Integer embeddingDimension;
    private String displayName;
    private Integer contextWindow;
    private Integer maxOutputTokens;
    private Boolean supportTools;
    private Boolean supportReasoning;
    private Boolean enabled;
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;

    private String providerName;
    private String providerProtocol;
    private Boolean providerEnabled;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getProviderId() {
        return providerId;
    }

    public void setProviderId(Long providerId) {
        this.providerId = providerId;
    }

    public String getModelCode() {
        return modelCode;
    }

    public void setModelCode(String modelCode) {
        this.modelCode = modelCode;
    }

    public String getModelType() {
        return modelType;
    }

    public void setModelType(String modelType) {
        this.modelType = modelType;
    }

    public Integer getEmbeddingDimension() {
        return embeddingDimension;
    }

    public void setEmbeddingDimension(Integer embeddingDimension) {
        this.embeddingDimension = embeddingDimension;
    }

    public Integer getMaxInputTokens() {
        return "EMBEDDING".equals(modelType) ? contextWindow : null;
    }

    public String getDisplayName() {
        return displayName;
    }

    public void setDisplayName(String displayName) {
        this.displayName = displayName;
    }

    public Integer getContextWindow() {
        return contextWindow;
    }

    public void setContextWindow(Integer contextWindow) {
        this.contextWindow = contextWindow;
    }

    public Integer getMaxOutputTokens() {
        return maxOutputTokens;
    }

    public void setMaxOutputTokens(Integer maxOutputTokens) {
        this.maxOutputTokens = maxOutputTokens;
    }

    public Boolean getSupportTools() {
        return supportTools;
    }

    public void setSupportTools(Boolean supportTools) {
        this.supportTools = supportTools;
    }

    public Boolean getSupportReasoning() {
        return supportReasoning;
    }

    public void setSupportReasoning(Boolean supportReasoning) {
        this.supportReasoning = supportReasoning;
    }

    public Boolean getEnabled() {
        return enabled;
    }

    public void setEnabled(Boolean enabled) {
        this.enabled = enabled;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public LocalDateTime getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(LocalDateTime updatedAt) {
        this.updatedAt = updatedAt;
    }

    public String getProviderName() {
        return providerName;
    }

    public void setProviderName(String providerName) {
        this.providerName = providerName;
    }

    public String getProviderProtocol() {
        return providerProtocol;
    }

    public void setProviderProtocol(String providerProtocol) {
        this.providerProtocol = providerProtocol;
    }

    public Boolean getProviderEnabled() {
        return providerEnabled;
    }

    public void setProviderEnabled(Boolean providerEnabled) {
        this.providerEnabled = providerEnabled;
    }
}
