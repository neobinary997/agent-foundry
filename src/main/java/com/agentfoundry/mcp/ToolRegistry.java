package com.agentfoundry.mcp;

import com.agentfoundry.runtime.api.ToolDefinition;

import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;

public final class ToolRegistry {

    public record RegisteredTool(
            McpServerConfig server,
            String exposedName,
            String originalToolName,
            String displayName,
            String description,
            Map<String, Object> inputSchema,
            boolean readOnly
    ) {
        public RegisteredTool(
                McpServerConfig server,
                String exposedName,
                String originalToolName,
                String displayName,
                String description,
                Map<String, Object> inputSchema
        ) {
            this(server, exposedName, originalToolName, displayName, description, inputSchema, false);
        }

        public ToolDefinition toToolDefinition() {
            return new ToolDefinition(exposedName, description, ToolSchemaCompactor.compactForModel(inputSchema));
        }
    }

    private final Map<String, RegisteredTool> byExposedName;
    private final List<ToolDefinition> toolDefinitions;

    private ToolRegistry(Map<String, RegisteredTool> byExposedName) {
        this.byExposedName = Map.copyOf(byExposedName);
        this.toolDefinitions = byExposedName.values().stream()
                .map(RegisteredTool::toToolDefinition)
                .toList();
    }

    public static ToolRegistry empty() {
        return new ToolRegistry(Map.of());
    }

    public static Builder builder() {
        return new Builder();
    }

    public List<ToolDefinition> toolDefinitions() {
        return toolDefinitions;
    }

    public Optional<RegisteredTool> resolve(String exposedName) {
        if (exposedName == null) {
            return Optional.empty();
        }
        return Optional.ofNullable(byExposedName.get(exposedName));
    }

    public boolean isEmpty() {
        return byExposedName.isEmpty();
    }

    public int size() {
        return byExposedName.size();
    }

    public static final class Builder {
        private final Map<String, RegisteredTool> entries = new LinkedHashMap<>();
        private final Set<String> denied = new HashSet<>();
        private final Set<String> conflicts = new HashSet<>();

        public Builder registerServerTools(
                McpServerConfig server,
                List<McpToolDescriptor> tools,
                Set<String> allowedToolNames
        ) {
            if (server == null || tools == null || tools.isEmpty()) {
                return this;
            }
            for (McpToolDescriptor tool : tools) {
                if (tool == null || tool.name() == null || tool.name().isBlank()) {
                    continue;
                }
                String exposedName = ToolNamespaceCodec.encode(server.id(), tool.name());
                if (allowedToolNames != null && !allowedToolNames.contains(tool.name())) {
                    denied.add(exposedName);
                    continue;
                }
                if (conflicts.contains(exposedName)) continue;
                // Distinct remote names can collapse to the same model-safe identifier.
                if (entries.containsKey(exposedName)) {
                    entries.remove(exposedName);
                    conflicts.add(exposedName);
                    continue;
                }
                String displayName = ToolNamespaceCodec.displayName(server.name(), tool.name());
                String desc = tool.description();
                if (desc == null || desc.isBlank()) {
                    desc = "[" + server.name() + "] " + tool.name();
                } else {
                    desc = "[" + server.name() + "] " + desc;
                }
                entries.put(exposedName, new RegisteredTool(
                        server,
                        exposedName,
                        tool.name(),
                        displayName,
                        desc,
                        tool.inputSchema(),
                        tool.isReadOnly()
                ));
            }
            return this;
        }

        boolean denied(String exposedName) {
            return denied.contains(exposedName);
        }

        boolean conflicting(String exposedName) {
            return conflicts.contains(exposedName);
        }

        public ToolRegistry build() {
            return new ToolRegistry(entries);
        }
    }
}
