package com.agentfoundry.channel;

import com.agentfoundry.agent.AgentSummary;

import java.time.LocalDateTime;

public record ChannelView(Long id, String name, String type, Long agentId, String agentName,
                          Boolean agentEnabled, String configSummary, boolean enabled,
                          String runtimeStatus, String lastError, long pendingCount,
                          LocalDateTime createdAt, LocalDateTime updatedAt) {
    public static ChannelView from(ChannelEntity channel, AgentSummary agent) {
        return new ChannelView(
                channel.getId(),
                channel.getName(),
                channel.getType(),
                channel.getAgentId(),
                agent != null ? agent.name() : null,
                agent != null ? agent.enabled() : null,
                channel.getConfigSummary(),
                Boolean.TRUE.equals(channel.getEnabled()),
                channel.getRuntimeStatus(),
                channel.getLastError(),
                channel.getPendingCount() == null ? 0 : channel.getPendingCount(),
                channel.getCreatedAt(),
                channel.getUpdatedAt()
        );
    }
}
