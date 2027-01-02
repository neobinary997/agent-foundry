package com.agentfoundry.mcp;

import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.ToolCall;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.function.Function;
import java.util.stream.Collectors;

@Component
public class McpToolRouter {

    private static final Logger log = LoggerFactory.getLogger(McpToolRouter.class);

    private final McpServerMapper mcpServerMapper;
    private final McpClientManager clientManager;
    private final CryptoService cryptoService;
    private final ObjectMapper objectMapper;
    private final ToolArgumentValidator argumentValidator;

    public McpToolRouter(
            McpServerMapper mcpServerMapper,
            McpClientManager clientManager,
            CryptoService cryptoService,
            ObjectMapper objectMapper
    ) {
        this.mcpServerMapper = mcpServerMapper;
        this.clientManager = clientManager;
        this.cryptoService = cryptoService;
        this.objectMapper = objectMapper;
        this.argumentValidator = new ToolArgumentValidator(objectMapper);
    }

    public enum Unavailable {
        SERVER_MISSING, DISABLED, UNBOUND, NOT_ALLOWED, NOT_LISTED, NAME_CONFLICT, MODEL_UNSUPPORTED
    }

    public record Resolution(ToolRegistry registry, Map<String, Unavailable> unavailable) {}

    public Resolution resolveTools(List<McpBindingSpec> bindings, Set<String> historicalNames, boolean supportTools) {
        var history = new LinkedHashMap<String, Long>();
        for (String name : historicalNames) {
            ToolNamespaceCodec.serverId(name).ifPresent(id -> history.put(name, id));
        }
        var bound = bindings.stream().map(McpBindingSpec::mcpServerId).distinct().toList();
        var serverMap = bound.isEmpty() || !supportTools ? Map.<Long, McpServerEntity>of()
                : mcpServerMapper.findByIds(bound).stream()
                        .collect(Collectors.toMap(McpServerEntity::getId, Function.identity()));

        var builder = ToolRegistry.builder();
        for (var binding : bindings) {
            var server = serverMap.get(binding.mcpServerId());
            if (server == null || !Boolean.TRUE.equals(server.getEnabled())) continue;
            var cachedTools = parseCachedTools(server.getCachedToolsJson());
            if (cachedTools.isEmpty()) continue;
            builder.registerServerTools(toConfig(server), cachedTools, binding.allowedTools());
        }
        var registry = builder.build();
        history.keySet().removeIf(name -> registry.resolve(name).isPresent());
        if (history.isEmpty()) return new Resolution(registry, Map.of());

        // Historical references never load credentials or register tools from an unbound server.
        var unbound = new LinkedHashSet<>(history.values());
        unbound.removeAll(bound);
        var existing = unbound.isEmpty() ? Set.<Long>of()
                : mcpServerMapper.findSummariesByIds(List.copyOf(unbound)).stream()
                        .map(McpServerSummary::id).collect(Collectors.toSet());
        var reasons = new LinkedHashMap<String, Unavailable>();
        history.forEach((name, id) -> {
            if (unbound.contains(id)) {
                reasons.put(name, existing.contains(id) ? Unavailable.UNBOUND : Unavailable.SERVER_MISSING);
            } else if (!supportTools) {
                reasons.put(name, Unavailable.MODEL_UNSUPPORTED);
            } else {
                var server = serverMap.get(id);
                if (server == null) reasons.put(name, Unavailable.SERVER_MISSING);
                else if (!Boolean.TRUE.equals(server.getEnabled())) reasons.put(name, Unavailable.DISABLED);
                else if (builder.conflicting(name)) reasons.put(name, Unavailable.NAME_CONFLICT);
                else if (builder.denied(name)) reasons.put(name, Unavailable.NOT_ALLOWED);
                else reasons.put(name, Unavailable.NOT_LISTED);
            }
        });

        return new Resolution(registry, Map.copyOf(reasons));
    }

    public ToolExecutionResult execute(
            ToolRegistry registry,
            ToolCall toolCall,
            int maxResultChars,
            CancellationToken cancellationToken
    ) {
        long startNanos = System.nanoTime();
        Optional<ToolRegistry.RegisteredTool> resolved = registry.resolve(toolCall.name());
        if (resolved.isEmpty()) {
            return new ToolExecutionResult(
                    true,
                    "未找到已注册的工具: " + toolCall.name(),
                    nanosToMs(System.nanoTime() - startNanos),
                    toolCall.name(), null, false
            );
        }
        ToolRegistry.RegisteredTool target = resolved.get();

        ToolArgumentValidator.ValidationResult validation =
                argumentValidator.parseAndValidate(toolCall.argumentsJson(), target.inputSchema());
        if (!validation.isValid()) {
            return new ToolExecutionResult(
                    true,
                    validation.errorMessage(),
                    nanosToMs(System.nanoTime() - startNanos),
                    target.displayName(), null, false
            );
        }
        Map<String, Object> arguments = validation.arguments();

        try {
            McpClientManager.RawCallResult raw = clientManager.callTool(
                    target.server(),
                    target.originalToolName(),
                    arguments,
                    cancellationToken
            );
            String truncated = ToolResultTruncator.truncate(raw.content(), maxResultChars);
            return new ToolExecutionResult(
                    raw.isError(),
                    truncated,
                    nanosToMs(System.nanoTime() - startNanos),
                    target.displayName(), raw.content() != null && !raw.content().equals(truncated), true
            );
        } catch (RuntimeException ex) {
            log.warn("MCP tool execution failed: serverId={}, tool={}, type={}",
                    target.server().id(), target.originalToolName(), ex.getClass().getSimpleName());
            String errorText = ToolResultTruncator.truncate(
                    "工具调用异常，执行结果未知。涉及写入时请先核对结果，勿直接重试（" + target.displayName() + "）",
                    maxResultChars
            );
            return new ToolExecutionResult(
                    true,
                    errorText,
                    nanosToMs(System.nanoTime() - startNanos),
                    target.displayName()
            );
        }
    }

    public McpServerConfig toConfig(McpServerEntity entity) {
        Map<String, String> authHeaders = decryptHeaders(entity.getAuthHeadersEncrypted());
        return new McpServerConfig(
                entity.getId(),
                entity.getName(),
                McpTransportType.fromCode(entity.getTransportType()),
                entity.getEndpointUrl(),
                authHeaders,
                entity.getAuthHeadersEncrypted() == null ? "" : entity.getAuthHeadersEncrypted(),
                entity.getTimeoutSeconds() != null ? entity.getTimeoutSeconds() : 30
        );
    }

    public List<McpToolDescriptor> parseCachedTools(String cachedToolsJson) {
        if (cachedToolsJson == null || cachedToolsJson.isBlank()) {
            return List.of();
        }
        try {
            return objectMapper.readValue(cachedToolsJson, new TypeReference<>() {});
        } catch (RuntimeException ex) {
            log.warn("Failed to parse cached_tools_json: {}", ex.getMessage());
            return List.of();
        }
    }

    public Set<String> parseAllowedTools(String allowedToolsJson) {
        List<String> names = ToolAllowlist.parse(objectMapper, allowedToolsJson);
        return names == null ? null : new LinkedHashSet<>(names);
    }

    private Map<String, String> decryptHeaders(String encrypted) {
        if (encrypted == null || encrypted.isBlank()) {
            return Map.of();
        }
        String json = cryptoService.decrypt(encrypted);
        return objectMapper.readValue(json, new TypeReference<>() {});
    }

    private static long nanosToMs(long nanos) {
        return Math.max(1L, nanos / 1_000_000L);
    }
}
