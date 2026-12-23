package com.agentfoundry.mcp;

import java.util.Map;

public record McpServerConfig(
        long id,
        String name,
        McpTransportType transportType,
        String endpointUrl,
        Map<String, String> authHeaders,
        String authHeadersFingerprint,
        int timeoutSeconds
) {
    public McpServerConfig {
        authHeaders = authHeaders == null ? Map.of() : Map.copyOf(authHeaders);
        authHeadersFingerprint = authHeadersFingerprint == null ? "" : authHeadersFingerprint;
        if (timeoutSeconds <= 0) {
            timeoutSeconds = 30;
        }
    }

    public String configFingerprint() {
        return transportType.name() + "|" + endpointUrl + "|" + authHeadersFingerprint + "|" + timeoutSeconds;
    }

    @Override
    public String toString() {
        return "McpServerConfig{"
                + "id=" + id
                + ", name='" + name + '\''
                + ", transportType=" + transportType
                + ", endpointUrl='" + endpointUrl + '\''
                + ", authHeaders=" + (authHeaders.isEmpty() ? "{}" : "[REDACTED:" + authHeaders.size() + "]")
                + ", timeoutSeconds=" + timeoutSeconds
                + '}';
    }
}
