package com.agentfoundry.mcp;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;

public final class ToolNamespaceCodec {

    public static final int MAX_EXPOSED_NAME_LENGTH = 64;
    private static final int HASH_SUFFIX_LENGTH = 8;

    private ToolNamespaceCodec() {
    }

    public static String encode(long serverId, String originalToolName) {
        String prefix = "mcp_" + serverId + "__";
        String raw = originalToolName == null ? "" : originalToolName.trim();
        String sanitized = raw.replaceAll("[^a-zA-Z0-9_-]", "_");
        if (sanitized.isEmpty()) {
            sanitized = "tool";
        }

        String candidate = prefix + sanitized;
        if (candidate.length() <= MAX_EXPOSED_NAME_LENGTH) {
            return candidate;
        }

        String hash = shortHash(raw);
        int available = MAX_EXPOSED_NAME_LENGTH - prefix.length() - 1 - HASH_SUFFIX_LENGTH;
        if (available <= 0) {
            String fallback = ("mcp_" + serverId + "_" + hash);
            return fallback.length() <= MAX_EXPOSED_NAME_LENGTH
                    ? fallback
                    : fallback.substring(0, MAX_EXPOSED_NAME_LENGTH);
        }
        String head = sanitized.substring(0, Math.min(available, sanitized.length()));
        return prefix + head + "_" + hash;
    }

    public static String displayName(String serverName, String originalToolName) {
        String s = (serverName == null || serverName.isBlank()) ? "mcp" : serverName.trim();
        String t = (originalToolName == null || originalToolName.isBlank()) ? "tool" : originalToolName.trim();
        return s + " / " + t;
    }

    private static String shortHash(String input) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] bytes = digest.digest(input.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(bytes, 0, 4);
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 unavailable", ex);
        }
    }
}
