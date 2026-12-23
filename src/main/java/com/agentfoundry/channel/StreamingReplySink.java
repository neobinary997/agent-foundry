package com.agentfoundry.channel;

import com.agentfoundry.runtime.AgentEventListener;

public interface StreamingReplySink extends AgentEventListener, AutoCloseable {
    /** 关闭后返回可公开展示的发送结果，不包含消息正文或原始异常。 */
    String deliverySummary();

    @Override
    void close();
}
