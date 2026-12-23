package com.agentfoundry.mcp;

import java.util.Locale;

public enum McpTransportType {
    STREAMABLE_HTTP,
    SSE;

    public static McpTransportType fromCode(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new IllegalArgumentException("MCP 传输类型不能为空");
        }
        return switch (raw.trim().toUpperCase(Locale.ROOT)) {
            case "STREAMABLE_HTTP" -> STREAMABLE_HTTP;
            case "SSE" -> SSE;
            default -> throw new IllegalArgumentException("不支持的 MCP 传输类型: " + raw);
        };
    }
}
