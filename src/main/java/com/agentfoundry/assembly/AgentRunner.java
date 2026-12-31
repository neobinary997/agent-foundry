package com.agentfoundry.assembly;

import com.agentfoundry.agent.AgentDirectory;
import com.agentfoundry.agent.AgentRuntimeSpec;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.llm.ChatModelFactory;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.runtime.AgentRuntime;
import com.agentfoundry.runtime.api.AgentEvent;
import com.agentfoundry.runtime.api.AgentEventListener;
import com.agentfoundry.runtime.api.AgentRunResult;
import com.agentfoundry.runtime.api.AgentRunStatus;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.RunDeadline;
import com.agentfoundry.runtime.api.RunFailureCode;
import com.agentfoundry.runtime.api.RunOptions;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.util.Objects;

/** Public application boundary. Session controls when a queued turn is resolved and started. */
@Component
public class AgentRunner {
    private static final Logger log = LoggerFactory.getLogger(AgentRunner.class);
    private final AgentDirectory agents;
    private final LlmModelDirectory models;
    private final ChatModelFactory factory;
    private final RunContextBuilder contexts;

    public AgentRunner(AgentDirectory agents, LlmModelDirectory models, ChatModelFactory factory, RunContextBuilder contexts) {
        this.agents = agents;
        this.models = models;
        this.factory = factory;
        this.contexts = contexts;
    }

    /** Validate before creating a session or a run. Do not resolve credentials while waiting in the queue. */
    public long admit(long agentId) {
        var agent = requireAgent(agentId);
        var error = models.checkChatModelReady(agent.modelId(), agent.requiresTools());
        if (error != null) throw new BizException(ErrorCode.CONFIGURATION_ERROR, error);
        return agent.modelId();
    }

    /** Reload the complete configuration at dequeue time. Only session metadata escapes this boundary. */
    public PreparedRun prepare(long agentId) {
        var agent = requireAgent(agentId);
        var model = factory.bind(agent.modelId(), agent.requiresTools(), agent.lowReasoningEffort(),
                !agent.knowledgeBaseIds().isEmpty() || !agent.skills().isEmpty());
        return new PreparedRun(model.modelId(), agent.historyWindowSize(),
                (input, listener, token) -> execute(agent, model, input, listener, token));
    }

    private AgentRuntimeSpec requireAgent(long id) {
        var agent = agents.findRuntimeSpec(id).orElseThrow(() ->
                new BizException(ErrorCode.NOT_FOUND, "Agent 不存在: id=" + id));
        if (!agent.enabled()) throw new BizException(ErrorCode.CONFIGURATION_ERROR, "Agent 已被禁用，无法执行对话");
        if (!"NATIVE".equalsIgnoreCase(agent.runtimeType())) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "暂不支持的执行引擎类型");
        }
        if (agent.modelId() == null) throw new BizException(ErrorCode.CONFIGURATION_ERROR, "Agent 未绑定模型");
        return agent;
    }

    public record PreparedRun(long modelId, int historyWindowSize, Execution execution) {}

    @FunctionalInterface
    public interface Execution {
        AgentRunResult execute(RunInput input, AgentEventListener listener, CancellationToken token);
    }

    private AgentRunResult execute(AgentRuntimeSpec agent, ChatModelFactory.BoundModel model, RunInput input,
                                   AgentEventListener listener, CancellationToken cancellation) {
        var token = Objects.requireNonNullElseGet(cancellation, CancellationToken::none);
        var events = Objects.requireNonNullElse(listener, AgentEventListener.NOOP);
        var options = new RunOptions(agent.maxSteps(), agent.runTimeoutSeconds(), agent.toolResultMaxChars(),
                model.contextWindow() == null ? RunOptions.DEFAULT_CONTEXT_WINDOW : model.contextWindow(),
                agent.maxTokens() == null ? model.maxOutputTokens() : agent.maxTokens(), agent.temperature());
        try (var deadline = new RunDeadline(options.runTimeoutSeconds(), token)) {
            if (deadline.stopped()) return preparationFailed(input, events, deadline);
            if (!agent.knowledgeBaseIds().isEmpty() && !agent.usesKnowledgeTool()) emit(events, new RetrievalStarted());
            try {
                var context = contexts.build(agent, input, options, model.supportTools(), token);
                return new AgentRuntime(model.chat()).executeWithin(context, events, deadline);
            } catch (RunContextBuilder.RetrievalFailure ex) {
                log.warn("Retrieval stopped: runId={}, type={}", input.runId(), ex.getCause().getClass().getSimpleName());
                return preparationFailed(input, events, deadline);
            }
        }
    }

    private static AgentRunResult preparationFailed(RunInput input, AgentEventListener events, RunDeadline deadline) {
        boolean stopped = deadline.stopped();
        boolean timeout = deadline.timedOut();
        String code = timeout ? RunFailureCode.TIMEOUT : stopped ? RunFailureCode.CANCELLED : "KNOWLEDGE_ERROR";
        String reason = timeout ? "任务执行超时，请缩小查询范围重试" : stopped ? "运行已停止" : "知识库检索失败，请稍后重试或检查知识库配置";
        var result = new AgentRunResult(input.runId(), timeout ? AgentRunStatus.TIMEOUT : AgentRunStatus.FAILED,
                "", 0, 0, 0, 0, reason, deadline.elapsedMs());
        input.recorder().recordResult(result);
        emit(events, new AgentEvent.RunFailed(input.runId(), code, reason));
        return result;
    }

    private static void emit(AgentEventListener listener, AgentEvent event) {
        try {
            listener.onEvent(event);
        } catch (RuntimeException ex) {
            log.debug("Listener failed on {}: {}", event.eventType(), ex.getClass().getSimpleName());
        }
    }
}
