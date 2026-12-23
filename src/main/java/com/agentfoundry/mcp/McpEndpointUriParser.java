package com.agentfoundry.mcp;

import java.net.URI;

public final class McpEndpointUriParser {

    public record ParsedEndpoint(String baseUri, String endpointPath) {
    }

    private McpEndpointUriParser() {
    }

    public static URI validatedUri(String rawUrl) {
        if (rawUrl == null || rawUrl.isBlank()) {
            throw new IllegalArgumentException("MCP Endpoint URL 不能为空");
        }
        URI uri;
        try {
            uri = URI.create(trimQueryParameters(rawUrl.strip()));
        } catch (IllegalArgumentException ex) {
            throw new IllegalArgumentException("MCP Endpoint URL 格式非法", ex);
        }

        String scheme = uri.getScheme();
        String host = uri.getHost();
        if (scheme == null || (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme))
                || host == null || host.isBlank()) {
            throw new IllegalArgumentException("MCP Endpoint URL 必须为合法的 http:// 或 https:// 地址");
        }
        return uri;
    }

    private static String trimQueryParameters(String url) {
        int query = url.indexOf('?');
        int fragment = url.indexOf('#');
        if (query < 0 || (fragment >= 0 && fragment < query)) {
            return url;
        }
        int end = fragment < 0 ? url.length() : fragment;
        // 只按第一个等号分隔，保留签名中的等号、重复参数和原始编码。
        String[] params = url.substring(query + 1, end).split("&", -1);
        for (int i = 0; i < params.length; i++) {
            String param = params[i];
            int equals = param.indexOf('=');
            params[i] = equals < 0 ? param.strip()
                    : param.substring(0, equals).strip() + "=" + param.substring(equals + 1).strip();
        }
        return url.substring(0, query + 1) + String.join("&", params) + url.substring(end);
    }

    public static ParsedEndpoint parse(String rawUrl) {
        URI uri = validatedUri(rawUrl);
        StringBuilder base = new StringBuilder();
        base.append(uri.getScheme().toLowerCase()).append("://").append(uri.getHost());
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
