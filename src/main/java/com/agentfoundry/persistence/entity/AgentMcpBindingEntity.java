package com.agentfoundry.persistence.entity;

import java.time.LocalDateTime;

public class AgentMcpBindingEntity {

    private Long id;
    private Long agentId;
    private Long mcpServerId;
    private String allowedToolsJson;
    private LocalDateTime createdAt;

    private String mcpServerName;
    private String mcpServerTransportType;
    private String mcpServerSyncStatus;
    private Boolean mcpServerEnabled;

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

    public Long getMcpServerId() {
        return mcpServerId;
    }

    public void setMcpServerId(Long mcpServerId) {
        this.mcpServerId = mcpServerId;
    }

    public String getAllowedToolsJson() {
        return allowedToolsJson;
    }

    public void setAllowedToolsJson(String allowedToolsJson) {
        this.allowedToolsJson = allowedToolsJson;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public String getMcpServerName() {
        return mcpServerName;
    }

    public void setMcpServerName(String mcpServerName) {
        this.mcpServerName = mcpServerName;
    }

    public String getMcpServerTransportType() {
        return mcpServerTransportType;
    }

    public void setMcpServerTransportType(String mcpServerTransportType) {
        this.mcpServerTransportType = mcpServerTransportType;
    }

    public String getMcpServerSyncStatus() {
        return mcpServerSyncStatus;
    }

    public void setMcpServerSyncStatus(String mcpServerSyncStatus) {
        this.mcpServerSyncStatus = mcpServerSyncStatus;
    }

    public Boolean getMcpServerEnabled() {
        return mcpServerEnabled;
    }

    public void setMcpServerEnabled(Boolean mcpServerEnabled) {
        this.mcpServerEnabled = mcpServerEnabled;
    }
}
