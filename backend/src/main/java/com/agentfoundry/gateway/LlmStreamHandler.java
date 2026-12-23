package com.agentfoundry.gateway;

public interface LlmStreamHandler {

    LlmStreamHandler NOOP = new LlmStreamHandler() {};

    default void onReasoningDelta(String delta) {
    }

    default void onTextDelta(String delta) {
    }
}
