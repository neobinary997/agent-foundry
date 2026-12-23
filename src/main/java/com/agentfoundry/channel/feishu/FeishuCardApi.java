package com.agentfoundry.channel.feishu;

public interface FeishuCardApi {
    String createCard(String initialText);
    void sendCard(String messageId, String chatId, String cardId);
    void updateCard(String cardId, String text, int sequence);
    void closeCard(String cardId, int sequence);
    void sendText(String messageId, String chatId, String text);

    default String sendCardWithRoute(String messageId, String chatId, String cardId) {
        sendCard(messageId, chatId, cardId);
        return "发送成功";
    }

    default String sendTextWithRoute(String messageId, String chatId, String text) {
        sendText(messageId, chatId, text);
        return "发送成功";
    }
}
