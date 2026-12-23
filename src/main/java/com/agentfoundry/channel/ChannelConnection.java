package com.agentfoundry.channel;

import java.util.function.Consumer;

public interface ChannelConnection extends AutoCloseable {
    void start(Consumer<ChannelMessage> inbound, Consumer<String> status) throws Exception;
    StreamingReplySink reply(String messageId, String chatId);
    void sendText(String messageId, String chatId, String text);
    String senderName(String senderId);

    @Override
    void close();
}
