package com.agentfoundry.mcp;

import java.net.URI;

public final class McpEndpointUriParser {

    public record ParsedEndpoint(String baseUri, String endpointPath) {
    }

    private McpEndpointUriParser() {
    }

    public static ParsedEndpoint parse(String rawUrl) {
        if (rawUrl == null || rawUrl.isBlank()) {
            throw new IllegalArgumentException("MCP Endpoint URL 不能为空");
        }
        String trimmed = rawUrl.trim();
        URI uri;
        try {
            uri = URI.create(trimmed);
        } catch (IllegalArgumentException ex) {
            throw new IllegalArgumentException("MCP Endpoint URL 格式非法", ex);
        }

        String scheme = uri.getScheme();
        String host = uri.getHost();
        if (scheme == null || (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme))
                || host == null || host.isBlank()) {
            throw new IllegalArgumentException("MCP Endpoint URL 必须为合法的 http:// 或 https:// 地址");
        }

        StringBuilder base = new StringBuilder();
        base.append(scheme.toLowerCase()).append("://").append(host);
        if (uri.getPort() > 0) {
            base.append(':').append(uri.getPort());
        }

        String rawPath = uri.getRawPath();
        String path = (rawPath == null || rawPath.isEmpty()) ? "/" : rawPath;
        String rawQuery = uri.getRawQuery();
        String endpointPath = (rawQuery != null && !rawQuery.isEmpty()) ? path + "?" + rawQuery : path;
        return new ParsedEndpoint(base.toString(), endpointPath);
    }
}
