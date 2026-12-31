package com.agentfoundry.agent;

import java.math.BigDecimal;
import java.time.LocalDateTime;

public class AgentEntity {

    private Long id;
    private String name;
    private String description;
    private String runtimeType;
    private String runtimeConfigJson;
    private Long modelId;
    private String systemPrompt;
    private BigDecimal temperature;
    private Integer maxTokens;
    private Integer maxSteps;
    private Integer runTimeoutSeconds;
    private Integer toolResultMaxChars;
    private Integer historyWindowSize;
    private Boolean enabled;
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;

    private Long[] skillIds = new Long[0];
    public Long[] getSkillIds() { return skillIds.clone(); }
    public void setSkillIds(Long[] ids) { skillIds = ids.clone(); }

    private Long[] knowledgeBaseIds = new Long[0];
    private String knowledgeMode = "AUTO";
    private int knowledgeTopK = 5;
    private double knowledgeMinScore = 0.3;
    private int knowledgeMaxChars = 6000;

    public Long[] getKnowledgeBaseIds() { return knowledgeBaseIds.clone(); }
    public void setKnowledgeBaseIds(Long[] ids) { knowledgeBaseIds = ids.clone(); }

    public String getKnowledgeMode() { return knowledgeMode; }
    public void setKnowledgeMode(String mode) { knowledgeMode = mode; }
    public boolean usesKnowledgeTool() { return "TOOL".equals(knowledgeMode) && knowledgeBaseIds.length > 0; }

    public int getKnowledgeTopK() { return knowledgeTopK; }
    public void setKnowledgeTopK(int value) { knowledgeTopK = value; }

    public double getKnowledgeMinScore() { return knowledgeMinScore; }
    public void setKnowledgeMinScore(double value) { knowledgeMinScore = value; }

    public int getKnowledgeMaxChars() { return knowledgeMaxChars; }
    public void setKnowledgeMaxChars(int value) { knowledgeMaxChars = value; }

    private String modelCode;
    private String modelDisplayName;
    private Boolean modelEnabled;
    private Long providerId;
    private String providerName;
    private String providerProtocol;
    private Boolean providerEnabled;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
    }

    public String getRuntimeType() {
        return runtimeType;
    }

    public void setRuntimeType(String runtimeType) {
        this.runtimeType = runtimeType;
    }

    public String getRuntimeConfigJson() {
        return runtimeConfigJson;
    }

    public void setRuntimeConfigJson(String runtimeConfigJson) {
        this.runtimeConfigJson = runtimeConfigJson;
    }

    public Long getModelId() {
        return modelId;
    }

    public void setModelId(Long modelId) {
        this.modelId = modelId;
    }

    public String getSystemPrompt() {
        return systemPrompt;
    }

    public void setSystemPrompt(String systemPrompt) {
        this.systemPrompt = systemPrompt;
    }

    public BigDecimal getTemperature() {
        return temperature;
    }

    public void setTemperature(BigDecimal temperature) {
        this.temperature = temperature;
    }

    public Integer getMaxTokens() {
        return maxTokens;
    }

    public void setMaxTokens(Integer maxTokens) {
        this.maxTokens = maxTokens;
    }

    public Integer getMaxSteps() {
        return maxSteps;
    }

    public void setMaxSteps(Integer maxSteps) {
        this.maxSteps = maxSteps;
    }

    public Integer getRunTimeoutSeconds() {
        return runTimeoutSeconds;
    }

    public void setRunTimeoutSeconds(Integer runTimeoutSeconds) {
        this.runTimeoutSeconds = runTimeoutSeconds;
    }

    public Integer getToolResultMaxChars() {
        return toolResultMaxChars;
    }

    public void setToolResultMaxChars(Integer toolResultMaxChars) {
        this.toolResultMaxChars = toolResultMaxChars;
    }

    public Integer getHistoryWindowSize() {
        return historyWindowSize;
    }

    public void setHistoryWindowSize(Integer historyWindowSize) {
        this.historyWindowSize = historyWindowSize;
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

    public String getModelCode() {
        return modelCode;
    }

    public void setModelCode(String modelCode) {
        this.modelCode = modelCode;
    }

    public String getModelDisplayName() {
        return modelDisplayName;
    }

    public void setModelDisplayName(String modelDisplayName) {
        this.modelDisplayName = modelDisplayName;
    }

    public Boolean getModelEnabled() {
        return modelEnabled;
    }

    public void setModelEnabled(Boolean modelEnabled) {
        this.modelEnabled = modelEnabled;
    }

    public Long getProviderId() {
        return providerId;
    }

    public void setProviderId(Long providerId) {
        this.providerId = providerId;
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
