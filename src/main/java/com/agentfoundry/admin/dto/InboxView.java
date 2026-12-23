package com.agentfoundry.admin.dto;

import java.time.LocalDateTime;

public record InboxView(Long id, Long channelId, String externalMessageId, String sessionKey, String executionSessionKey,
                        String chatType, String externalChatId, String senderId, String senderName,
                        String content, String status, Long boundAgentId, Long runId, String statusReason,
                        LocalDateTime receivedAt, LocalDateTime processedAt) {
}
