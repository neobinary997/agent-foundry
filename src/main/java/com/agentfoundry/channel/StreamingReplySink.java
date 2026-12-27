package com.agentfoundry.channel;

public interface StreamingReplySink extends AutoCloseable {

    void onTextDelta(String delta);

    /** 通知渠道展示工具调用进度；{@code safeToolName} 为 null 时展示通用进度提示。 */
    void onToolProgress(String safeToolName);

    void onCompleted(String finalText);

    void onFailed(String safeUserMessage);

    /** 关闭后返回可公开展示的发送结果，不包含消息正文或原始异常。 */
    String deliverySummary();

    @Override
    void close();
}
