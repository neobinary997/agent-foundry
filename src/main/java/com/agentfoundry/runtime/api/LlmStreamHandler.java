package com.agentfoundry.runtime.api;

public interface LlmStreamHandler {

    LlmStreamHandler NOOP = new LlmStreamHandler() {};

    /** Time spent waiting for a model permit, before entering the protocol client. */
    default void onAdmitted(long waitNanos, boolean lowEffort) {
    }

    default void onReasoningDelta(String delta) {
    }

    default void onTextDelta(String delta) {
    }
}
