package com.agentfoundry.persistence.entity;

import java.time.LocalDateTime;

public class ChannelEntity {

    private Long id;
    private Long agentId;
    private Long pendingCount;
    private String name;
    private String type;
    private String configEncrypted;
    private String configSummary;
    private String runtimeStatus;
    private String lastError;
    private String agentName;
    private Boolean enabled;
    private Boolean agentEnabled;
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public Long getPendingCount() {
        return pendingCount;
    }

    public void setPendingCount(Long pendingCount) {
        this.pendingCount = pendingCount;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getType() {
        return type;
    }

    public void setType(String type) {
        this.type = type;
    }

    public String getConfigEncrypted() {
        return configEncrypted;
    }

    public void setConfigEncrypted(String configEncrypted) {
        this.configEncrypted = configEncrypted;
    }

    public String getConfigSummary() {
        return configSummary;
    }

    public void setConfigSummary(String configSummary) {
        this.configSummary = configSummary;
    }

    public String getRuntimeStatus() {
        return runtimeStatus;
    }

    public void setRuntimeStatus(String runtimeStatus) {
        this.runtimeStatus = runtimeStatus;
    }

    public String getLastError() {
        return lastError;
    }

    public void setLastError(String lastError) {
        this.lastError = lastError;
    }

    public String getAgentName() {
        return agentName;
    }

    public void setAgentName(String agentName) {
        this.agentName = agentName;
    }

    public Boolean getEnabled() {
        return enabled;
    }

    public void setEnabled(Boolean enabled) {
        this.enabled = enabled;
    }

    public Boolean getAgentEnabled() {
        return agentEnabled;
    }

    public void setAgentEnabled(Boolean agentEnabled) {
        this.agentEnabled = agentEnabled;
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
}
