package com.agentfoundry.assembly;

import com.agentfoundry.agent.AgentRuntimeSpec;
import com.agentfoundry.knowledge.KnowledgeRetrievalService;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.ToolRegistry;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.RunContext;
import com.agentfoundry.runtime.api.RunOptions;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

@Component
public final class RunContextBuilder {
    private final McpToolRouter router;
    private final ToolAssembler tools;
    private final KnowledgeContext knowledge;

    public RunContextBuilder(McpToolRouter router, KnowledgeRetrievalService retrieval, ObjectMapper json) {
        this.router = router;
        this.tools = new ToolAssembler(router);
        this.knowledge = new KnowledgeContext(retrieval, json);
    }

    RunContext build(AgentRuntimeSpec agent, RunInput input, RunOptions options, boolean supportTools,
                     CancellationToken token) {
        var registry = supportTools && !agent.mcpBindings().isEmpty()
                ? router.buildRegistry(agent.mcpBindings()) : ToolRegistry.empty();
        KnowledgeContext.Prompt prompt;
        try {
            prompt = knowledge.prepare(agent, input, token);
        } catch (RuntimeException failure) {
            throw new RetrievalFailure(failure);
        }
        return new RunContext(input.runId(), prompt.system(), input.historyMessages(), prompt.user(),
                tools.assemble(registry, prompt.search(), input.trace()), options, input.recorder());
    }

    /** Applied to stored calls even if the tool is no longer enabled on the current run. */
    public static boolean replayable(String toolName) {
        return ToolAssembler.replayable(toolName);
    }

    static final class RetrievalFailure extends RuntimeException {
        RetrievalFailure(Throwable cause) { super(cause); }
    }
}
