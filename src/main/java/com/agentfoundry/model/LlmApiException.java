package com.agentfoundry.model;

import java.util.BitSet;
import java.util.Map;

public class LlmApiException extends RuntimeException {

    private final int statusCode;
    private final boolean retryable;
    private final String safeMessage;
    private final boolean rejectsReasoningEffort;

    public LlmApiException(int statusCode, boolean retryable, String safeMessage) {
        this(statusCode, retryable, safeMessage, null);
    }

    public LlmApiException(int statusCode, boolean retryable, String safeMessage, Throwable cause) {
        this(statusCode, retryable, safeMessage, cause, safeMessage != null && safeMessage.contains("reasoning_effort"));
    }

    private LlmApiException(int statusCode, boolean retryable, String safeMessage, Throwable cause,
                            boolean mentionsReasoningEffort) {
        super(safeMessage, cause);
        this.statusCode = statusCode;
        this.retryable = retryable;
        this.safeMessage = safeMessage;
        this.rejectsReasoningEffort = (statusCode == 400 || statusCode == 422) && mentionsReasoningEffort;
    }

    static LlmApiException fromResponse(int statusCode, String detail, LlmRequest request, Throwable cause) {
        // Keep the capability signal even when redaction removes part of the parameter name.
        return new LlmApiException(statusCode, isRetryableStatus(statusCode),
                sanitize(detail, request.apiKey(), request.extraHeaders()), cause, detail.contains("reasoning_effort"));
    }

    public boolean rejectsReasoningEffort() {
        return rejectsReasoningEffort;
    }

    public int statusCode() {
        return statusCode;
    }

    public boolean retryable() {
        return retryable;
    }

    public String safeMessage() {
        return safeMessage;
    }

    public static boolean isRetryableStatus(int statusCode) {
        return statusCode == 408 || statusCode == 429 || (statusCode >= 500 && statusCode < 600);
    }

    public static String sanitize(String rawMessage, String apiKey, Map<String, String> headers) {
        if (rawMessage == null || rawMessage.isBlank()) {
            return "模型接口调用失败";
        }
        // Mark on the original input. A short header can overlap a key or another header.
        var hidden = new BitSet();
        markMatches(rawMessage, apiKey, hidden);
        for (var value : headers.values()) markMatches(rawMessage, value, hidden);

        var safe = new StringBuilder();
        int cursor = 0;
        for (int start = hidden.nextSetBit(0); start >= 0; start = hidden.nextSetBit(cursor)) {
            safe.append(rawMessage, cursor, start).append("[REDACTED]");
            cursor = hidden.nextClearBit(start);
        }
        safe.append(rawMessage, cursor, rawMessage.length());
        return safe.length() > 500 ? safe.substring(0, 500) + "..." : safe.toString();
    }

    private static void markMatches(String message, String value, BitSet hidden) {
        if (value == null || value.isBlank()) return;
        String secret = value.strip();
        for (int offset = message.indexOf(secret); offset >= 0; offset = message.indexOf(secret, offset + 1)) {
            hidden.set(offset, offset + secret.length());
        }
    }
}
