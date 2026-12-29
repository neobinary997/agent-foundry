package com.agentfoundry.assembly;

import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.ToolRegistry;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.Tool;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.runtime.api.ToolDefinition;
import com.agentfoundry.runtime.api.ToolResult;

import java.util.ArrayList;
import java.util.List;
import java.util.function.Consumer;

/** Bind approved capabilities once. The SDK never receives routers, credentials or retrieval services. */
final class ToolAssembler {
    private final McpToolRouter router;

    ToolAssembler(McpToolRouter router) {
        this.router = router;
    }

    List<Tool> assemble(ToolRegistry registry, KnowledgeSearchTool search, Consumer<KnowledgeTrace> trace) {
        var tools = new ArrayList<Tool>();
        for (var definition : registry.toolDefinitions()) {
            var target = registry.resolve(definition.name()).orElseThrow();
            tools.add(new RemoteTool(registry, target, definition));
        }
        if (search != null) tools.add(new SearchTool(search, trace));
        return List.copyOf(tools);
    }

    static boolean replayable(String name) {
        return !KnowledgeSearchTool.NAME.equals(name);
    }

    private final class RemoteTool implements Tool {
        private final ToolRegistry registry;
        private final ToolRegistry.RegisteredTool target;
        private final ToolDefinition definition;

        RemoteTool(ToolRegistry registry, ToolRegistry.RegisteredTool target, ToolDefinition definition) {
            this.registry = registry;
            this.target = target;
            this.definition = definition;
        }

        @Override public ToolDefinition definition() { return definition; }
        @Override public String name() { return target.originalToolName(); }
        @Override public String displayName() { return target.displayName(); }
        @Override public boolean parallelReadOnly() { return target.readOnly(); }
        @Override public int timeoutSeconds() { return target.server().timeoutSeconds(); }

        @Override
        public ToolResult execute(ToolCall call, int maxChars, CancellationToken token) {
            var result = router.execute(registry, call, maxChars, token);
            return new ToolResult(result.isError(), result.content(), result.durationMs());
        }
    }

    private static final class SearchTool implements Tool {
        private final KnowledgeSearchTool search;
        private final Consumer<KnowledgeTrace> trace;
        private final List<KnowledgeTrace.Call> calls = new ArrayList<>();
        private int sourceCount;

        SearchTool(KnowledgeSearchTool search, Consumer<KnowledgeTrace> trace) {
            this.search = search;
            this.trace = trace;
            trace.accept(KnowledgeTrace.tool(calls));
        }

        @Override public ToolDefinition definition() { return KnowledgeSearchTool.DEFINITION; }
        @Override public String displayName() { return KnowledgeSearchTool.DISPLAY_NAME; }
        @Override public boolean available() { return search.available(); }
        @Override public boolean sensitive() { return true; }
        @Override public ToolResult unavailableResult() { return record(KnowledgeSearchTool.limit()); }

        @Override
        public ToolResult execute(ToolCall call, int maxChars, CancellationToken token) {
            var response = search.execute(call, maxChars, token);
            if (token.isCancelled()) return new ToolResult(true, "", response.tool().durationMs());
            return record(response);
        }

        private ToolResult record(KnowledgeSearchTool.Result response) {
            var result = response.tool();
            var entry = KnowledgeTrace.Call.of(response.status(), result.durationMs(), response.hits(), sourceCount);
            sourceCount += entry.hits().size();
            calls.add(entry);
            return new ToolResult(result.isError(), result.content(), result.durationMs(), entry.summary(), entry.summary());
        }

        @Override
        public void onResult(ToolCall call, ToolResult result) {
            trace.accept(KnowledgeTrace.tool(calls));
        }
    }
}
