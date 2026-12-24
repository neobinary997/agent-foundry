package com.agentfoundry.gateway;

public final class LlmUrlUtils {

    private LlmUrlUtils() {
    }

    public static String buildOpenAiChatUrl(String baseUrl) {
        return openAiUrl(baseUrl, "/chat/completions");
    }

    public static String buildOpenAiEmbeddingsUrl(String baseUrl) {
        return openAiUrl(baseUrl, "/embeddings");
    }

    private static String openAiUrl(String baseUrl, String endpoint) {
        String normalized = stripTrailingSlashes(baseUrl);
        for (String suffix : new String[]{"/chat/completions", "/embeddings"}) {
            if (normalized.endsWith(suffix)) {
                return normalized.substring(0, normalized.length() - suffix.length()) + endpoint;
            }
        }
        return normalized + (normalized.endsWith("/v1") ? "" : "/v1") + endpoint;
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
