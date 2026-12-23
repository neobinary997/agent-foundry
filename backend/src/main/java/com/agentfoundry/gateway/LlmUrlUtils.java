package com.agentfoundry.gateway;

public final class LlmUrlUtils {

    private LlmUrlUtils() {
    }

    public static String buildOpenAiChatUrl(String baseUrl) {
        String normalized = stripTrailingSlashes(baseUrl);
        if (normalized.endsWith("/chat/completions")) {
            return normalized;
        }
        if (normalized.endsWith("/v1")) {
            return normalized + "/chat/completions";
        }
        return normalized + "/v1/chat/completions";
    }

    public static String buildAnthropicMessagesUrl(String baseUrl) {
        String normalized = stripTrailingSlashes(baseUrl);
        if (normalized.endsWith("/messages")) {
            return normalized;
        }
        if (normalized.endsWith("/v1")) {
            return normalized + "/messages";
        }
        return normalized + "/v1/messages";
    }

    private static String stripTrailingSlashes(String url) {
        if (url == null || url.isBlank()) {
            throw new IllegalArgumentException("baseUrl must not be blank");
        }
        String trimmed = url.trim();
        int end = trimmed.length();
        while (end > 0 && trimmed.charAt(end - 1) == '/') {
            end--;
        }
        return trimmed.substring(0, end);
    }
}
