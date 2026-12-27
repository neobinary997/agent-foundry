package com.agentfoundry.channel;

public record ChannelMessage(String messageId, String chatId, String senderId, ChannelChatType chatType, String content) {
}
