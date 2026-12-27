package com.agentfoundry.channel.feishu;

import com.agentfoundry.channel.ChannelChatType;
import com.lark.oapi.service.im.v1.model.EventMessage;
import com.lark.oapi.service.im.v1.model.EventSender;
import com.lark.oapi.service.im.v1.model.MentionEvent;
import com.lark.oapi.service.im.v1.model.P2MessageReceiveV1;
import com.lark.oapi.service.im.v1.model.P2MessageReceiveV1Data;
import com.lark.oapi.service.im.v1.model.UserId;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

class FeishuMessageMapperTest {
    private final FeishuMessageMapper mapper = new FeishuMessageMapper(new ObjectMapper());

    @Test
    void removesOnlyBotMentionInGroup() {
        var event = event("group", "text", "{\"text\":\"@_user_1 ask @_user_10\"}");
        event.getEvent().getMessage().setMentions(new MentionEvent[]{
                mention("@_user_1", "bot"), mention("@_user_10", "other")});
        var result = mapper.map(event, "bot");
        assertEquals(ChannelChatType.GROUP, result.chatType());
        assertEquals("ask @_user_10", result.content());
    }

    @Test
    void ignoresGroupWithoutBotMentionAndBotSenders() {
        var event = event("group", "text", "{\"text\":\"hello\"}");
        event.getEvent().getMessage().setMentions(new MentionEvent[]{mention("@_user_1", "other")});
        assertNull(mapper.map(event, "bot"));
        event.getEvent().getSender().setSenderType("app");
        assertNull(mapper.map(event, "bot"));
    }

    @Test
    void acceptsUnsupportedDirectMessageWithoutContent() {
        var result = mapper.map(event("p2p", "image", "{}"), "bot");
        assertEquals(ChannelChatType.DM, result.chatType());
        assertNull(result.content());
    }

    @Test
    void ignoresMalformedTextAndSelfMessages() {
        assertNull(mapper.map(event("p2p", "text", "invalid"), "bot"));
        var event = event("p2p", "text", "{\"text\":\"hello\"}");
        event.getEvent().getSender().getSenderId().setOpenId("bot");
        assertNull(mapper.map(event, "bot"));
    }

    private static P2MessageReceiveV1 event(String chatType, String messageType, String content) {
        var id = new UserId();
        id.setOpenId("user");
        var sender = new EventSender();
        sender.setSenderId(id);
        sender.setSenderType("user");
        var message = new EventMessage();
        message.setMessageId("message");
        message.setChatId("chat");
        message.setChatType(chatType);
        message.setMessageType(messageType);
        message.setContent(content);
        var data = new P2MessageReceiveV1Data();
        data.setSender(sender);
        data.setMessage(message);
        var event = new P2MessageReceiveV1();
        event.setEvent(data);
        return event;
    }

    private static MentionEvent mention(String key, String openId) {
        var id = new UserId();
        id.setOpenId(openId);
        var mention = new MentionEvent();
        mention.setKey(key);
        mention.setId(id);
        return mention;
    }
}
