package com.agentfoundry.runtime;

public enum RunFailureCode {
    MAX_STEPS_EXCEEDED,
    TIMEOUT,
    CANCELLED,
    QUEUE_FULL,
    CONFIGURATION_ERROR,
    KNOWLEDGE_ERROR,
    LLM_ERROR,
    INTERNAL_ERROR
}
