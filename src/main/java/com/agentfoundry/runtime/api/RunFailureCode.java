package com.agentfoundry.runtime.api;

public final class RunFailureCode {
    private RunFailureCode() {}

    public static final String MAX_STEPS_EXCEEDED = "MAX_STEPS_EXCEEDED";
    public static final String TIMEOUT = "TIMEOUT";
    public static final String CANCELLED = "CANCELLED";
    public static final String LLM_ERROR = "LLM_ERROR";
    public static final String INTERNAL_ERROR = "INTERNAL_ERROR";
}
