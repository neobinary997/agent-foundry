package com.agentfoundry.runtime.api;

/** Only user-safe details may cross the model boundary. */
public final class ModelException extends RuntimeException {
    public enum Kind { RETRYABLE, FAILED, RETRY_WITH_DEFAULTS, UNSUPPORTED_TOOL_CHOICE }

    private final Kind kind;

    public ModelException(Kind kind, String safeMessage) {
        super(safeMessage);
        this.kind = kind;
    }

    public Kind kind() {
        return kind;
    }
}
