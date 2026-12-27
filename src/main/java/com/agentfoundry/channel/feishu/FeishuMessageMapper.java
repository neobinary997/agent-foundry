package com.agentfoundry.channel.feishu;

import com.agentfoundry.channel.ChannelChatType;
import com.agentfoundry.channel.ChannelMessage;
import com.lark.oapi.service.im.v1.model.P2MessageReceiveV1;
import tools.jackson.databind.ObjectMapper;

import java.util.regex.Pattern;

final class FeishuMessageMapper {
    private final ObjectMapper json;

    FeishuMessageMapper(ObjectMapper json) {
        this.json = json;
    }

    ChannelMessage map(P2MessageReceiveV1 event, String botOpenId) {
        if (event == null || event.getEvent() == null) {
            return null;
        }
        var sender = event.getEvent().getSender();
        var message = event.getEvent().getMessage();
        if (sender == null || !"user".equals(sender.getSenderType()) || sender.getSenderId() == null
                || message == null || blank(message.getMessageId()) || blank(message.getChatId())) {
            return null;
        }
        String senderId = sender.getSenderId().getOpenId();
        if (blank(senderId) || senderId.equals(botOpenId)) {
            return null;
        }
        ChannelChatType type;
        if ("p2p".equals(message.getChatType())) {
            type = ChannelChatType.DM;
        } else if ("group".equals(message.getChatType())) {
            type = ChannelChatType.GROUP;
        } else {
            return null;
        }
        String content = null;
        if ("text".equals(message.getMessageType())) {
            try {
                content = json.readTree(message.getContent()).path("text").asText("");
            } catch (RuntimeException ex) {
                return null;
            }
        }
        if (type == ChannelChatType.GROUP) {
            boolean mentioned = false;
            if (message.getMentions() != null) {
                for (var mention : message.getMentions()) {
                    if (mention != null && mention.getId() != null && !blank(botOpenId)
                            && botOpenId.equals(mention.getId().getOpenId()) && !blank(mention.getKey())) {
                        mentioned = true;
                        if (content != null) {
                            content = content.replaceAll(Pattern.quote(mention.getKey()) + "(?![\\w])", "").strip();
                        }
                    }
                }
            }
            if (!mentioned) {
                return null;
            }
        }
        if (content != null && content.isBlank()) {
            return null;
        }
        return new ChannelMessage(message.getMessageId(), message.getChatId(), senderId, type, content);
    }

    private static boolean blank(String value) {
        return value == null || value.isBlank();
    }
}
