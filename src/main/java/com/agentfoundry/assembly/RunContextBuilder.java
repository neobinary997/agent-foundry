package com.agentfoundry.assembly;

import com.agentfoundry.agent.AgentRuntimeSpec;
import com.agentfoundry.knowledge.KnowledgeRetrievalService;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.ToolNamespaceCodec;
import com.agentfoundry.mcp.ToolRegistry;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.RunContext;
import com.agentfoundry.runtime.api.RunOptions;
import com.agentfoundry.skill.SkillDirectory;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.Map;

@Component
public final class RunContextBuilder {
    private final McpToolRouter router;
    private final ToolAssembler tools;
    private final KnowledgeContext knowledge;
    private final SkillDirectory skills;
    private final ObjectMapper json;

    public RunContextBuilder(McpToolRouter router, KnowledgeRetrievalService retrieval, ObjectMapper json,
                             SkillDirectory skills) {
        this.skills = skills;
        this.json = json;
        this.router = router;
        this.tools = new ToolAssembler(router);
        this.knowledge = new KnowledgeContext(retrieval, json);
    }

    RunContext build(AgentRuntimeSpec agent, RunInput input, RunOptions options, boolean supportTools,
                     CancellationToken token) {
        var historicalNames = new LinkedHashSet<String>();
        for (var message : input.historyMessages()) {
            for (var call : message.toolCalls()) historicalNames.add(call.name());
        }
        var resolved = historicalNames.isEmpty() && (agent.mcpBindings().isEmpty() || !supportTools)
                ? new McpToolRouter.Resolution(ToolRegistry.empty(), Map.of())
                : router.resolveTools(agent.mcpBindings(), historicalNames, supportTools);
        KnowledgeContext.Prompt prompt;
        try {
            prompt = knowledge.prepare(agent, input, token);
        } catch (RuntimeException failure) {
            throw new RetrievalFailure(failure);
        }
        String system = withToolStatus(prompt.system(), resolved.unavailable());
        int catalogChars = 0;
        var bound = new ArrayList<>(tools.assemble(resolved.registry(), prompt.search(), input.trace()));
        if (supportTools && !agent.skills().isEmpty()) {
            var context = new SkillContext(skills, agent, input.rawQuestion(), json);
            String catalog = context.prompt();
            catalogChars = catalog.length();
            system += catalog;
            bound.addAll(context.tools());
        }
        return new RunContext(input.runId(), system, input.historyMessages(), prompt.user(), bound, options,
                input.recorder(), catalogChars, prompt.user().length() - input.currentUserPrompt().length());
    }

    public static boolean isMcpTool(String name) {
        return ToolNamespaceCodec.serverId(name).isPresent();
    }

    private static String withToolStatus(String system, Map<String, McpToolRouter.Unavailable> unavailable) {
        if (unavailable.isEmpty()) return system;
        var notice = new StringBuilder(system).append("\n以下历史 MCP 工具本轮不可调用。历史结果仅供参考，不代表最新状态。")
                .append("仅在影响当前任务时向用户说明原因，必要时请用户确认配置。");
        unavailable.entrySet().stream().sorted(Map.Entry.comparingByKey()).forEach(entry -> {
            String reason = switch (entry.getValue()) {
                case SERVER_MISSING -> "所属 MCP 服务已删除或不存在";
                case DISABLED -> "所属 MCP 服务已停用";
                case UNBOUND -> "当前 Agent 已解除该服务绑定";
                case NOT_ALLOWED -> "当前工具白名单未授权";
                case NOT_LISTED -> "当前同步的工具列表中没有此工具";
                case NAME_CONFLICT -> "工具名称冲突";
                case MODEL_UNSUPPORTED -> "当前模型不支持工具调用";
            };
            notice.append('\n').append(entry.getKey()).append(" — ").append(reason);
        });
        return notice.toString();
    }

    static final class RetrievalFailure extends RuntimeException {
        RetrievalFailure(Throwable cause) { super(cause); }
    }
}
