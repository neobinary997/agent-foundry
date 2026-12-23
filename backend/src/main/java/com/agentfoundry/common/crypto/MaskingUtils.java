package com.agentfoundry.common.crypto;

public final class MaskingUtils {

    private MaskingUtils() {
    }

    public static String maskApiKey(String rawKey) {
        if (rawKey == null || rawKey.isBlank()) {
            return "";
        }
        String trimmed = rawKey.trim();
        int len = trimmed.length();
        if (len <= 4) {
            return "****";
        }
        if (len <= 8) {
            return trimmed.substring(0, 2) + "****";
        }
        String suffix = trimmed.substring(len - 4);
        if (trimmed.startsWith("sk-")) {
            return "sk-****" + suffix;
        }
        return trimmed.substring(0, 3) + "****" + suffix;
    }
}
