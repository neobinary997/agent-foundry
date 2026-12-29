package com.agentfoundry.mcp;

import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.common.concurrent.CancellationToken;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeSet;

@Service
public class McpServerAdminService {

    private static final int DEFAULT_TIMEOUT_SECONDS = 30;
    private static final String SYNC_PENDING = "PENDING";
    private static final String SYNC_OK = "OK";
    private static final String SYNC_FAILED = "FAILED";

    private final McpServerMapper mcpServerMapper;
    private final List<McpServerUsageGuard> usageGuards;
    private final McpClientManager mcpClientManager;
    private final McpToolRouter mcpToolRouter;
    private final CryptoService cryptoService;
    private final ObjectMapper objectMapper;

    public McpServerAdminService(
            McpServerMapper mcpServerMapper,
            McpClientManager mcpClientManager,
            McpToolRouter mcpToolRouter,
            CryptoService cryptoService,
            ObjectMapper objectMapper
    ) {
        this(mcpServerMapper, List.of(), mcpClientManager, mcpToolRouter, cryptoService, objectMapper);
    }

    @Autowired
    public McpServerAdminService(
            McpServerMapper mcpServerMapper,
            List<McpServerUsageGuard> usageGuards,
            McpClientManager mcpClientManager,
            McpToolRouter mcpToolRouter,
            CryptoService cryptoService,
            ObjectMapper objectMapper
    ) {
        this.mcpServerMapper = mcpServerMapper;
        this.usageGuards = usageGuards == null ? List.of() : List.copyOf(usageGuards);
        this.mcpClientManager = mcpClientManager;
        this.mcpToolRouter = mcpToolRouter;
        this.cryptoService = cryptoService;
        this.objectMapper = objectMapper;
    }

    public record Summary(long id, String name, boolean enabled, String syncStatus, int toolsCount) {}

    public List<Summary> summaries(String keyword, String transportType, Boolean enabled) {
        String normalizedType = normalizeTransport(transportType);
        String normalizedKeyword = trimToNull(keyword);
        return mcpServerMapper.findSummaries(normalizedKeyword, normalizedType, enabled);
    }

    private String normalizeTransport(String transportType) {
        return transportType == null || transportType.isBlank() ? null : parseTransportType(transportType).name();
    }

    public record ListItem(long id, String name, String description, String transportType, String endpointUrl,
                           boolean hasAuthHeaders, String syncStatus, int toolsCount, boolean enabled) {}

    public List<ListItem> compactList(String keyword, String transportType, Boolean enabled) {
        return mcpServerMapper.findCompact(trimToNull(keyword), normalizeTransport(transportType), enabled);
    }

    public List<McpServerView> list(String keyword, String transportType, Boolean enabled) {
        String normalizedType = normalizeTransport(transportType);
        String normalizedKeyword = trimToNull(keyword);
        return mcpServerMapper.findAll(normalizedKeyword, normalizedType, enabled).stream()
                .map(this::toView)
                .toList();
    }

    public McpServerView getById(Long id) {
        return toView(requireServer(id));
    }

    @Transactional
    public McpServerView create(SaveMcpServerRequest req) {
        if (req.headerChanges() != null) {
            throw new BizException(ErrorCode.BAD_REQUEST, "新建 MCP 服务时请提供完整请求头");
        }
        String name = req.name().trim();
        McpTransportType transportType = parseTransportType(req.transportType());
        String endpointUrl = validateEndpointUrl(req.endpointUrl());

        if (mcpServerMapper.findByName(name) != null) {
            throw new BizException(ErrorCode.CONFLICT, "MCP 服务名称已存在: " + name);
        }

        McpServerEntity entity = new McpServerEntity();
        entity.setName(name);
        entity.setDescription(trimToNull(req.description()));
        entity.setTransportType(transportType.name());
        entity.setEndpointUrl(endpointUrl);
        entity.setAuthHeadersEncrypted(encryptAuthHeaders(req.authHeaders()));
        entity.setTimeoutSeconds(req.timeoutSeconds() != null ? req.timeoutSeconds() : DEFAULT_TIMEOUT_SECONDS);
        entity.setSyncStatus(SYNC_PENDING);
        entity.setEnabled(req.enabled() == null || req.enabled());

        mcpServerMapper.insert(entity);
        return toView(requireServer(entity.getId()));
    }

    @Transactional
    public McpServerView update(Long id, SaveMcpServerRequest req) {
        McpServerEntity existing = requireServer(id);
        String name = req.name().trim();
        McpTransportType transportType = parseTransportType(req.transportType());
        String endpointUrl = validateEndpointUrl(req.endpointUrl());

        McpServerEntity duplicate = mcpServerMapper.findByName(name);
        if (duplicate != null && !duplicate.getId().equals(id)) {
            throw new BizException(ErrorCode.CONFLICT, "MCP 服务名称已存在: " + name);
        }

        existing.setName(name);
        existing.setDescription(trimToNull(req.description()));
        existing.setTransportType(transportType.name());
        existing.setEndpointUrl(endpointUrl);

        if (req.headerChanges() != null && !req.headerChanges().isEmpty()) {
            if (Boolean.TRUE.equals(req.clearAuthHeaders()) || req.authHeaders() != null) {
                throw new BizException(ErrorCode.BAD_REQUEST, "请求头不能同时按项修改和整体替换或清空");
            }
            existing.setAuthHeadersEncrypted(applyHeaderChanges(existing.getAuthHeadersEncrypted(), req.headerChanges()));
        } else if (Boolean.TRUE.equals(req.clearAuthHeaders())) {
            existing.setAuthHeadersEncrypted(null);
        } else if (req.authHeaders() != null && !req.authHeaders().isEmpty()) {
            existing.setAuthHeadersEncrypted(encryptAuthHeaders(req.authHeaders()));
        }

        if (req.timeoutSeconds() != null) {
            existing.setTimeoutSeconds(req.timeoutSeconds());
        }
        if (req.enabled() != null) {
            existing.setEnabled(req.enabled());
        }

        mcpServerMapper.update(existing);
        mcpClientManager.invalidate(id);
        return toView(requireServer(id));
    }

    @Transactional
    public McpServerView toggleEnabled(Long id, boolean enabled) {
        requireServer(id);
        mcpServerMapper.updateEnabled(id, enabled);
        if (!enabled) {
            mcpClientManager.invalidate(id);
        }
        return toView(requireServer(id));
    }

    @Transactional
    public void delete(Long id) {
        requireServer(id);
        for (McpServerUsageGuard guard : usageGuards) {
            guard.ensureCanDelete(id);
        }
        mcpServerMapper.deleteById(id);
        mcpClientManager.invalidate(id);
    }

    public McpSyncResult syncTools(Long id) {
        return syncTools(id, CancellationToken.none());
    }

    public McpSyncResult syncTools(Long id, CancellationToken cancellationToken) {
        CancellationToken token = cancellationToken != null ? cancellationToken : CancellationToken.none();
        McpServerEntity entity = requireServer(id);
        McpServerConfig config = mcpToolRouter.toConfig(entity);
        long startNanos = System.nanoTime();
        LocalDateTime now = LocalDateTime.now(ZoneOffset.UTC);

        try {
            List<McpToolDescriptor> tools = mcpClientManager.syncTools(config, token);
            if (token.isCancelled()) {
                long durationMs = Math.max(1L, (System.nanoTime() - startNanos) / 1_000_000L);
                return new McpSyncResult(false, 0, List.of(), durationMs, now, "同步已取消");
            }
            String cachedJson = objectMapper.writeValueAsString(tools);
            mcpServerMapper.updateSyncResult(id, cachedJson, now, SYNC_OK, null);
            mcpClientManager.invalidate(id);
            long durationMs = Math.max(1L, (System.nanoTime() - startNanos) / 1_000_000L);
            return new McpSyncResult(true, tools.size(), tools, durationMs, now, null);
        } catch (RuntimeException ex) {
            long durationMs = Math.max(1L, (System.nanoTime() - startNanos) / 1_000_000L);
            if (token.isCancelled()) {
                return new McpSyncResult(false, 0, List.of(), durationMs, now, "同步已取消");
            }
            String safeError = extractSafeError(ex);
            mcpServerMapper.updateSyncResult(
                    id,
                    entity.getCachedToolsJson(),
                    entity.getLastSyncedAt(),
                    SYNC_FAILED,
                    safeError
            );
            return new McpSyncResult(false, 0, List.of(), durationMs, now, safeError);
        }
    }

    private McpServerView toView(McpServerEntity entity) {
        List<McpToolDescriptor> cachedTools = mcpToolRouter.parseCachedTools(entity.getCachedToolsJson());
        List<String> headerKeys = extractHeaderKeys(entity.getAuthHeadersEncrypted());
        return new McpServerView(
                entity.getId(),
                entity.getName(),
                entity.getDescription(),
                entity.getTransportType(),
                entity.getEndpointUrl(),
                entity.getAuthHeadersEncrypted() != null && !entity.getAuthHeadersEncrypted().isBlank(),
                headerKeys,
                entity.getTimeoutSeconds() != null ? entity.getTimeoutSeconds() : DEFAULT_TIMEOUT_SECONDS,
                entity.getSyncStatus() != null ? entity.getSyncStatus() : SYNC_PENDING,
                entity.getLastSyncedAt(),
                entity.getLastError(),
                cachedTools.size(),
                cachedTools,
                Boolean.TRUE.equals(entity.getEnabled()),
                entity.getCreatedAt(),
                entity.getUpdatedAt()
        );
    }

    private McpServerEntity requireServer(Long id) {
        McpServerEntity entity = mcpServerMapper.findById(id);
        if (entity == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "MCP 服务不存在: id=" + id);
        }
        return entity;
    }

    private McpTransportType parseTransportType(String raw) {
        try {
            return McpTransportType.fromCode(raw);
        } catch (IllegalArgumentException ex) {
            throw new BizException(ErrorCode.BAD_REQUEST, "不支持的传输类型，仅支持 STREAMABLE_HTTP 或 SSE");
        }
    }

    private String validateEndpointUrl(String raw) {
        try {
            return McpEndpointUriParser.validatedUri(raw).toString();
        } catch (IllegalArgumentException ex) {
            throw new BizException(ErrorCode.BAD_REQUEST, ex.getMessage());
        }
    }

    private String encryptAuthHeaders(Map<String, String> headers) {
        if (headers == null || headers.isEmpty()) {
            return null;
        }
        Map<String, String> cleaned = new LinkedHashMap<>();
        for (Map.Entry<String, String> entry : headers.entrySet()) {
            if (entry.getKey() != null && !entry.getKey().isBlank() && entry.getValue() != null) {
                cleaned.put(entry.getKey().trim(), entry.getValue());
            }
        }
        if (cleaned.isEmpty()) {
            return null;
        }
        return cryptoService.encrypt(objectMapper.writeValueAsString(cleaned));
    }

    private String applyHeaderChanges(String encrypted, Map<String, String> changes) {
        var headers = decryptHeaders(encrypted);
        var seen = new TreeSet<>(String.CASE_INSENSITIVE_ORDER);
        for (var entry : changes.entrySet()) {
            String key = entry.getKey().trim();
            String value = entry.getValue();
            if (key.isEmpty() || !seen.add(key) || (value != null && value.isBlank())) {
                throw new BizException(ErrorCode.BAD_REQUEST, "请求头名称重复或请求头未填写完整");
            }
            headers.keySet().removeIf(key::equalsIgnoreCase);
            if (value != null) {
                headers.put(key, value);
            }
        }
        return encryptAuthHeaders(headers);
    }

    private LinkedHashMap<String, String> decryptHeaders(String encrypted) {
        if (encrypted == null || encrypted.isBlank()) {
            return new LinkedHashMap<>();
        }
        try {
            return objectMapper.readValue(cryptoService.decrypt(encrypted), new TypeReference<>() {});
        } catch (RuntimeException ex) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "无法读取已保存的请求头，请检查加密配置");
        }
    }

    private List<String> extractHeaderKeys(String encrypted) {
        try {
            return List.copyOf(decryptHeaders(encrypted).keySet());
        } catch (BizException ex) {
            // 保留已配置状态，避免将错误提示当作可编辑的请求头名称。
            return List.of();
        }
    }

    private static String extractSafeError(Throwable ex) {
        Throwable root = ex;
        while (root.getCause() != null && root.getCause() != root) {
            root = root.getCause();
        }
        String msg = root.getMessage();
        if (msg == null || msg.isBlank()) {
            msg = root.getClass().getSimpleName();
        }
        return msg.length() > 500 ? msg.substring(0, 500) : msg;
    }

    private static String trimToNull(String value) {
        return (value == null || value.isBlank()) ? null : value.trim();
    }
}
