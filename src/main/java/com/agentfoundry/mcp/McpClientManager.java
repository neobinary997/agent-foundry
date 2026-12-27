package com.agentfoundry.mcp;

import com.agentfoundry.config.HttpProperties;
import com.agentfoundry.common.concurrent.CancellationToken;
import io.modelcontextprotocol.client.McpClient;
import io.modelcontextprotocol.client.McpSyncClient;
import io.modelcontextprotocol.client.transport.HttpClientSseClientTransport;
import io.modelcontextprotocol.client.transport.HttpClientStreamableHttpTransport;
import io.modelcontextprotocol.client.transport.customizer.McpSyncHttpClientRequestCustomizer;
import io.modelcontextprotocol.spec.McpClientTransport;
import io.modelcontextprotocol.spec.McpSchema;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.DisposableBean;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.locks.ReentrantLock;

@Component
public class McpClientManager implements DisposableBean {

    private static final Logger log = LoggerFactory.getLogger(McpClientManager.class);
    private static final String CLIENT_NAME = "AgentFoundry";
    private static final String CLIENT_VERSION = "1.0.0";
    private static final int MAX_LIST_PAGES = 50;

    private record CachedClient(String fingerprint, McpSyncClient client) {
    }

    public record RawCallResult(boolean isError, String content) {
    }

    private final HttpProperties properties;
    private final ObjectMapper objectMapper;
    private final ConcurrentHashMap<Long, CachedClient> clientCache = new ConcurrentHashMap<>();
    private final ConcurrentHashMap<Long, ReentrantLock> serverLocks = new ConcurrentHashMap<>();

    public McpClientManager(HttpProperties properties, ObjectMapper objectMapper) {
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    public List<McpToolDescriptor> syncTools(McpServerConfig config) {
        return syncTools(config, CancellationToken.none());
    }

    public List<McpToolDescriptor> syncTools(McpServerConfig config, CancellationToken cancellationToken) {
        CancellationToken token = cancellationToken != null ? cancellationToken : CancellationToken.none();
        if (token.isCancelled()) {
            throw new IllegalStateException("MCP 工具同步已取消");
        }
        McpSyncClient client = buildClient(config);
        Thread callerThread = Thread.currentThread();
        AtomicBoolean finished = new AtomicBoolean(false);
        Runnable cancelAction = () -> {
            if (finished.compareAndSet(false, true)) {
                closeImmediately(client);
                callerThread.interrupt();
            }
        };
        token.onCancel(cancelAction);
        try {
            client.initialize();
            List<McpToolDescriptor> allTools = new ArrayList<>();
            String cursor = null;
            for (int page = 0; page < MAX_LIST_PAGES; page++) {
                if (token.isCancelled()) {
                    throw new IllegalStateException("MCP 工具同步已取消");
                }
                McpSchema.ListToolsResult result = cursor == null
                        ? client.listTools()
                        : client.listTools(cursor);
                if (result != null && result.tools() != null) {
                    for (McpSchema.Tool tool : result.tools()) {
                        Boolean readOnlyHint = tool.annotations() != null ? tool.annotations().readOnlyHint() : null;
                        allTools.add(new McpToolDescriptor(
                                tool.name(),
                                tool.description(),
                                tool.inputSchema(),
                                readOnlyHint
                        ));
                    }
                }
                String nextCursor = result != null ? result.nextCursor() : null;
                if (nextCursor == null || nextCursor.isBlank()) {
                    break;
                }
                cursor = nextCursor;
            }
            if (token.isCancelled()) {
                throw new IllegalStateException("MCP 工具同步已取消");
            }
            return List.copyOf(allTools);
        } catch (RuntimeException ex) {
            if (token.isCancelled()) {
                throw new IllegalStateException("MCP 工具同步已取消");
            }
            throw ex;
        } finally {
            finished.set(true);
            token.removeOnCancel(cancelAction);
            if (token.isCancelled()) {
                Thread.interrupted();
                closeImmediately(client);
            } else {
                closeQuietly(client);
            }
        }
    }

    public RawCallResult callTool(
            McpServerConfig config,
            String originalToolName,
            Map<String, Object> arguments,
            CancellationToken cancellationToken
    ) {
        CancellationToken token = cancellationToken != null ? cancellationToken : CancellationToken.none();
        if (token.isCancelled()) {
            return new RawCallResult(true, "工具调用已取消");
        }

        McpSyncClient client = getOrCreateClient(config);
        if (token.isCancelled()) {
            return new RawCallResult(true, "工具调用已取消");
        }
        Thread callerThread = Thread.currentThread();
        AtomicBoolean finished = new AtomicBoolean(false);
        Runnable cancelAction = () -> {
            if (finished.compareAndSet(false, true)) {
                callerThread.interrupt();
            }
        };
        token.onCancel(cancelAction);
        try {
            McpSchema.CallToolRequest request = new McpSchema.CallToolRequest(
                    originalToolName, arguments != null ? arguments : Map.of());
            McpSchema.CallToolResult result = client.callTool(request);
            return toRawCallResult(result);
        } catch (RuntimeException ex) {
            if (token.isCancelled()) {
                return new RawCallResult(true, "工具调用已取消");
            }
            // A disconnected response does not establish whether the tool already ran.
            invalidateIfSame(config.id(), client);
            throw ex;
        } finally {
            finished.set(true);
            token.removeOnCancel(cancelAction);
            if (Thread.interrupted() && !token.isCancelled()) {
                Thread.currentThread().interrupt();
            }
        }
    }

    public void invalidate(long serverId) {
        ReentrantLock lock = serverLocks.computeIfAbsent(serverId, ignored -> new ReentrantLock());
        lock.lock();
        try {
            CachedClient removed = clientCache.remove(serverId);
            if (removed != null) {
                closeQuietly(removed.client());
            }
        } finally {
            lock.unlock();
        }
    }

    @Override
    public void destroy() {
        for (Long serverId : List.copyOf(clientCache.keySet())) {
            invalidate(serverId);
        }
    }

    McpSyncClient getOrCreateClient(McpServerConfig config) {
        String fingerprint = config.configFingerprint();
        CachedClient existing = clientCache.get(config.id());
        if (existing != null && existing.fingerprint().equals(fingerprint) && existing.client().isInitialized()) {
            return existing.client();
        }

        ReentrantLock lock = serverLocks.computeIfAbsent(config.id(), ignored -> new ReentrantLock());
        lock.lock();
        try {
            CachedClient current = clientCache.get(config.id());
            if (current != null && current.fingerprint().equals(fingerprint) && current.client().isInitialized()) {
                return current.client();
            }
            if (current != null) {
                clientCache.remove(config.id());
                closeQuietly(current.client());
            }
            McpSyncClient created = createAndInitializeClient(config);
            clientCache.put(config.id(), new CachedClient(fingerprint, created));
            return created;
        } finally {
            lock.unlock();
        }
    }

    private void invalidateIfSame(long serverId, McpSyncClient target) {
        ReentrantLock lock = serverLocks.computeIfAbsent(serverId, ignored -> new ReentrantLock());
        lock.lock();
        try {
            CachedClient current = clientCache.get(serverId);
            if (current != null && current.client() == target) {
                clientCache.remove(serverId);
                closeQuietly(current.client());
            }
        } finally {
            lock.unlock();
        }
    }

    private McpSyncClient createAndInitializeClient(McpServerConfig config) {
        McpSyncClient client = buildClient(config);
        try {
            client.initialize();
            return client;
        } catch (RuntimeException ex) {
            closeQuietly(client);
            throw ex;
        }
    }

    McpSyncClient buildClient(McpServerConfig config) {
        McpClientTransport transport = buildTransport(config);
        Duration requestTimeout = Duration.ofSeconds(config.timeoutSeconds());
        Duration initTimeout = Duration.ofSeconds(Math.min(config.timeoutSeconds(), 20));
        return McpClient.sync(transport)
                .clientInfo(new McpSchema.Implementation(CLIENT_NAME, CLIENT_VERSION))
                .requestTimeout(requestTimeout)
                .initializationTimeout(initTimeout)
                .build();
    }

    private McpClientTransport buildTransport(McpServerConfig config) {
        McpEndpointUriParser.ParsedEndpoint parsed = McpEndpointUriParser.parse(config.endpointUrl());
        Duration connectTimeout = Duration.ofSeconds(
                Math.max(3, properties.getConnectTimeoutSeconds())
        );
        Map<String, String> headers = config.authHeaders();
        McpSyncHttpClientRequestCustomizer customizer = (builder, method, uri, body, context) -> {
            for (Map.Entry<String, String> entry : headers.entrySet()) {
                builder.setHeader(entry.getKey(), entry.getValue());
            }
        };

        return switch (config.transportType()) {
            case STREAMABLE_HTTP -> HttpClientStreamableHttpTransport.builder(parsed.baseUri())
                    .endpoint(parsed.endpointPath())
                    .connectTimeout(connectTimeout)
                    .openConnectionOnStartup(false)
                    .addHttpRequestCustomizer(customizer)
                    .build();
            case SSE -> HttpClientSseClientTransport.builder(parsed.baseUri())
                    .sseEndpoint(parsed.endpointPath())
                    .connectTimeout(connectTimeout)
                    .addHttpRequestCustomizer(customizer)
                    .build();
        };
    }

    private RawCallResult toRawCallResult(McpSchema.CallToolResult result) {
        if (result == null) {
            return new RawCallResult(false, "");
        }
        boolean isError = Boolean.TRUE.equals(result.isError());
        List<String> parts = new ArrayList<>();
        if (result.content() != null) {
            for (McpSchema.Content content : result.content()) {
                if (content instanceof McpSchema.TextContent textContent) {
                    if (textContent.text() != null) {
                        parts.add(textContent.text());
                    }
                } else if (content instanceof McpSchema.ImageContent imageContent) {
                    parts.add("[返回了非文本资源: image/" + safeString(imageContent.mimeType()) + "]");
                } else if (content instanceof McpSchema.AudioContent audioContent) {
                    parts.add("[返回了非文本资源: audio/" + safeString(audioContent.mimeType()) + "]");
                } else if (content instanceof McpSchema.EmbeddedResource embedded) {
                    McpSchema.ResourceContents rc = embedded.resource();
                    if (rc instanceof McpSchema.TextResourceContents textResource && textResource.text() != null) {
                        parts.add(textResource.text());
                    } else {
                        String mime = rc != null ? safeString(rc.mimeType()) : "resource";
                        parts.add("[返回了非文本资源: " + mime + "]");
                    }
                } else if (content instanceof McpSchema.ResourceLink link) {
                    parts.add("[返回了资源链接: " + safeString(link.name()) + " (" + safeString(link.uri()) + ")]");
                } else if (content != null) {
                    parts.add("[返回了非文本资源: " + safeString(content.type()) + "]");
                }
            }
        }
        String joined = String.join("\n", parts);
        if (joined.isBlank() && result.structuredContent() != null) {
            joined = objectMapper.writeValueAsString(result.structuredContent());
        }
        return new RawCallResult(isError, joined);
    }

    private static String safeString(String value) {
        return (value == null || value.isBlank()) ? "unknown" : value;
    }

    private void closeImmediately(McpSyncClient client) {
        if (client == null) {
            return;
        }
        try {
            client.close();
        } catch (RuntimeException ex) {
            log.debug("MCP client immediate close failed: type={}", ex.getClass().getSimpleName());
        }
    }

    private void closeQuietly(McpSyncClient client) {
        if (client == null) {
            return;
        }
        try {
            client.closeGracefully();
        } catch (RuntimeException ex) {
            log.debug("MCP client close failed: type={}", ex.getClass().getSimpleName());
        }
    }
}
