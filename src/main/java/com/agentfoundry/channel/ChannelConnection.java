package com.agentfoundry.channel;

import java.util.function.BooleanSupplier;
import java.util.function.Consumer;

public interface ChannelConnection extends AutoCloseable {
    void start(Consumer<ChannelMessage> inbound, Consumer<String> status) throws Exception;
    interface Draft extends AutoCloseable {
        /** Recheck ownership on the sending thread, including before any fallback. */
        StreamingReplySink publish(BooleanSupplier current);

        @Override
        void close();
    }

    /** Optional draft preparation, without publishing anything to the chat. */
    default Draft prepareReply(String messageId, String chatId) { return null; }

    StreamingReplySink reply(String messageId, String chatId);
    void sendText(String messageId, String chatId, String text);
    String senderName(String senderId);

    @Override
    void close();
}
