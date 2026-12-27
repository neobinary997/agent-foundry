package com.agentfoundry.persistence.entity;

import java.time.LocalDateTime;

public record ChannelInboxEntity(
        Long id,
        Long channelId,
        String externalMessageId,
        String sessionKey,
        String executionSessionKey,
        String chatType,
        String externalChatId,
        String senderId,
        String senderName,
        String content,
        String status,
        Long boundAgentId,
        Long runId,
        String statusReason,
        LocalDateTime receivedAt,
        LocalDateTime processedAt
) {
}
