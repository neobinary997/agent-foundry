package com.agentfoundry.runtime;

public enum AgentRunStatus {
    QUEUED,
    RUNNING,
    COMPLETED,
    MAX_STEPS_EXCEEDED,
    TIMEOUT,
    FAILED
}
