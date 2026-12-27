package com.agentfoundry.admin.dto;

import com.agentfoundry.persistence.entity.ChannelInboxEntity;

import java.time.LocalDateTime;

public record InboxView(Long id, Long channelId, String externalMessageId, String sessionKey, String executionSessionKey,
                        String chatType, String externalChatId, String senderId, String senderName,
                        String content, String status, Long boundAgentId, Long runId, String statusReason,
                        LocalDateTime receivedAt, LocalDateTime processedAt) {

    public static InboxView from(ChannelInboxEntity entity) {
        return new InboxView(
                entity.id(),
                entity.channelId(),
                entity.externalMessageId(),
                entity.sessionKey(),
                entity.executionSessionKey(),
                entity.chatType(),
                entity.externalChatId(),
                entity.senderId(),
                entity.senderName(),
                entity.content(),
                entity.status(),
                entity.boundAgentId(),
                entity.runId(),
                entity.statusReason(),
                entity.receivedAt(),
                entity.processedAt()
        );
    }
}
