package com.agentfoundry.session;

public record InboundMessage(
        String sessionKey,
        SessionSourceType sourceType,
        ChatType chatType,
        Long channelId,
        Long agentId,
        String externalChatId,
        String externalUserId,
        String senderId,
        String senderName,
        String content,
        Long inboundMessageId,
        String sessionTitle
) {
}
