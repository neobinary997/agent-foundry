package com.agentfoundry.runtime.api;

/** Synchronous history callbacks. A terminal result is recorded before its public event. */
public interface RunRecorder {
    RunRecorder NOOP = new RunRecorder() {};

    default void recordMessage(LlmMessage message) {}
    default void recordResult(AgentRunResult result) {}
}
