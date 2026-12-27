package com.agentfoundry.runtime;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.gateway.ToolDefinition;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.ToolExecutionResult;
import com.agentfoundry.mcp.ToolRegistry;

import java.util.ArrayList;
import java.util.List;
import java.util.function.Consumer;

/** The tools exposed to this run. Only the working conversation receives raw retrieval results. */
public final class RunTools {
    private final ToolRegistry remote;
    private final McpToolRouter router;
    private final KnowledgeSearchTool search;
    private final Consumer<KnowledgeTrace> record;
    private final List<KnowledgeTrace.Call> calls = new ArrayList<>();
    private int sourceCount;

    RunTools(ToolRegistry remote, McpToolRouter router, KnowledgeSearchTool search, Consumer<KnowledgeTrace> record) {
        this.remote = remote;
        this.router = router;
        this.search = search;
        this.record = record;
        if (search != null) record.accept(KnowledgeTrace.tool(calls));
    }

    List<ToolDefinition> definitions() {
        if (search == null || !search.available()) return remote.toolDefinitions();
        var tools = new ArrayList<>(remote.toolDefinitions());
        tools.add(KnowledgeSearchTool.DEFINITION);
        return tools;
    }

    public static boolean isKnowledgeSearch(String name) {
        return KnowledgeSearchTool.NAME.equals(name);
    }

    static ToolCall forHistory(ToolCall call) {
        return isKnowledgeSearch(call.name()) ? new ToolCall(call.id(), call.name(), "{}") : call;
    }

    String toolName(ToolCall call) {
        if (isKnowledgeSearch(call.name())) return KnowledgeSearchTool.NAME;
        return remote.resolve(call.name()).map(ToolRegistry.RegisteredTool::originalToolName).orElse(call.name());
    }

    String displayName(ToolCall call) {
        if (isKnowledgeSearch(call.name())) return KnowledgeSearchTool.DISPLAY_NAME;
        return remote.resolve(call.name()).map(ToolRegistry.RegisteredTool::displayName).orElse(call.name());
    }

    boolean isParallelReadOnly(ToolCall call) {
        if (call == null || isKnowledgeSearch(call.name())) {
            return false;
        }
        return remote.resolve(call.name()).map(ToolRegistry.RegisteredTool::readOnly).orElse(false);
    }

    record Outcome(ToolExecutionResult result, String historyContent) {}

    Outcome execute(ToolCall call, int maxChars, CancellationToken token) {
        if (isKnowledgeSearch(call.name()) && search != null) {
            // Multiple calls can arrive in the same step. The tool enforces the remaining budget per call.
            var response = search.execute(call, maxChars, token);
            if (token.isCancelled()) {
                return new Outcome(response.tool(), "");
            }
            var entry = KnowledgeTrace.Call.of(response.status(), response.tool().durationMs(), response.hits(), sourceCount);
            sourceCount += entry.hits().size();
            calls.add(entry);
            record.accept(KnowledgeTrace.tool(calls));
            return new Outcome(response.tool(), entry.summary());
        }
        if (remote.resolve(call.name()).isEmpty()) {
            String error = "未找到已注册的工具";
            return new Outcome(new ToolExecutionResult(true, error, 0, displayName(call)), error);
        }
        var result = router.execute(remote, call, maxChars, token);
        return new Outcome(result, result.content());
    }
}
