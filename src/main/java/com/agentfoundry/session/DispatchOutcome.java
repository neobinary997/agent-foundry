package com.agentfoundry.session;

public record DispatchOutcome(
        long runId,
        boolean succeeded,
        String statusCode,
        String finalText,
        String errorMessage
) {
    public static DispatchOutcome completed(long runId, String finalText) {
        return new DispatchOutcome(runId, true, "COMPLETED", finalText, null);
    }

    public static DispatchOutcome failed(long runId, String statusCode, String errorMessage) {
        return new DispatchOutcome(runId, false, statusCode, "", errorMessage);
    }
}
