package com.agentfoundry.mcp;

import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.persistence.entity.AgentMcpBindingEntity;
import com.agentfoundry.persistence.entity.McpServerEntity;
import com.agentfoundry.persistence.mapper.AgentMcpBindingMapper;
import com.agentfoundry.persistence.mapper.McpServerMapper;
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

    private final AgentMcpBindingMapper bindingMapper;
    private final McpServerMapper mcpServerMapper;
    private final McpClientManager clientManager;
    private final CryptoService cryptoService;
    private final ObjectMapper objectMapper;

    public McpToolRouter(
            AgentMcpBindingMapper bindingMapper,
            McpServerMapper mcpServerMapper,
            McpClientManager clientManager,
            CryptoService cryptoService,
            ObjectMapper objectMapper
    ) {
        this.bindingMapper = bindingMapper;
        this.mcpServerMapper = mcpServerMapper;
        this.clientManager = clientManager;
        this.cryptoService = cryptoService;
        this.objectMapper = objectMapper;
    }

    public ToolRegistry buildRegistryForAgent(long agentId) {
        List<AgentMcpBindingEntity> bindings = bindingMapper.findByAgentId(agentId);
        if (bindings == null || bindings.isEmpty()) {
            return ToolRegistry.empty();
        }
        List<Long> serverIds = bindings.stream()
                .map(AgentMcpBindingEntity::getMcpServerId)
                .distinct()
                .toList();
        Map<Long, McpServerEntity> serverMap = mcpServerMapper.findByIds(serverIds).stream()
                .collect(Collectors.toMap(McpServerEntity::getId, Function.identity()));

        ToolRegistry.Builder builder = ToolRegistry.builder();
        for (AgentMcpBindingEntity binding : bindings) {
            McpServerEntity server = serverMap.get(binding.getMcpServerId());
            if (server == null || !Boolean.TRUE.equals(server.getEnabled())) {
                continue;
            }
            List<McpToolDescriptor> cachedTools = parseCachedTools(server.getCachedToolsJson());
            if (cachedTools.isEmpty()) {
                continue;
            }
            Set<String> allowedTools = parseAllowedTools(binding.getAllowedToolsJson());
            McpServerConfig config = toConfig(server);
            builder.registerServerTools(config, cachedTools, allowedTools);
        }
        return builder.build();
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
                    toolCall.name()
            );
        }
        ToolRegistry.RegisteredTool target = resolved.get();

        Map<String, Object> arguments;
        try {
            arguments = parseArguments(toolCall.argumentsJson());
        } catch (RuntimeException ex) {
            return new ToolExecutionResult(
                    true,
                    "工具参数 JSON 解析失败，请检查参数格式后重试",
                    nanosToMs(System.nanoTime() - startNanos),
                    target.displayName()
            );
        }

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
                    target.displayName()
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

    private Map<String, Object> parseArguments(String argumentsJson) {
        if (argumentsJson == null || argumentsJson.isBlank()) {
            return Map.of();
        }
        Map<String, Object> parsed = objectMapper.readValue(argumentsJson, new TypeReference<>() {});
        return parsed == null ? Map.of() : new LinkedHashMap<>(parsed);
    }

    private static long nanosToMs(long nanos) {
        return Math.max(1L, nanos / 1_000_000L);
    }
}
