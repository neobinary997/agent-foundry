package com.agentfoundry.channel;

import com.agentfoundry.session.ChatType;

public record ChannelMessage(String messageId, String chatId, String senderId, ChatType chatType, String content) {
}
