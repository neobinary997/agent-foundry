package com.agentfoundry.model;

public class LlmApiException extends RuntimeException {

    private final int statusCode;
    private final boolean retryable;
    private final String safeMessage;

    public LlmApiException(int statusCode, boolean retryable, String safeMessage) {
        super(safeMessage);
        this.statusCode = statusCode;
        this.retryable = retryable;
        this.safeMessage = safeMessage;
    }

    public LlmApiException(int statusCode, boolean retryable, String safeMessage, Throwable cause) {
        super(safeMessage, cause);
        this.statusCode = statusCode;
        this.retryable = retryable;
        this.safeMessage = safeMessage;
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

    public static String sanitize(String rawMessage, String apiKey, java.util.Map<String, String> headers) {
        if (rawMessage == null || rawMessage.isBlank()) {
            return "模型接口调用失败";
        }
        String sanitized = rawMessage;
        for (String value : headers.values()) {
            if (value != null && !value.isBlank()) sanitized = sanitized.replace(value.strip(), "[REDACTED]");
        }
        if (apiKey != null && !apiKey.isBlank()) {
            sanitized = sanitized.replace(apiKey, "[REDACTED]");
            String trimmed = apiKey.trim();
            if (!trimmed.isEmpty()) {
                sanitized = sanitized.replace(trimmed, "[REDACTED]");
            }
        }
        if (sanitized.length() > 500) {
            return sanitized.substring(0, 500) + "...";
        }
        return sanitized;
    }
}
