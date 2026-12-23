package com.agentfoundry.session;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.gateway.CancellationToken;
import com.agentfoundry.gateway.LlmMessage;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.ToolRegistry;
import com.agentfoundry.persistence.entity.AgentEntity;
import com.agentfoundry.persistence.entity.AgentRunEntity;
import com.agentfoundry.persistence.entity.ChatMessageEntity;
import com.agentfoundry.persistence.entity.ChatSessionEntity;
import com.agentfoundry.persistence.entity.LlmModelEntity;
import com.agentfoundry.persistence.entity.LlmProviderEntity;
import com.agentfoundry.persistence.mapper.AgentMapper;
import com.agentfoundry.persistence.mapper.AgentRunMapper;
import com.agentfoundry.persistence.mapper.ChatMessageMapper;
import com.agentfoundry.persistence.mapper.ChatSessionMapper;
import com.agentfoundry.persistence.mapper.LlmModelMapper;
import com.agentfoundry.persistence.mapper.LlmProviderMapper;
import com.agentfoundry.runtime.AgentEvent;
import com.agentfoundry.runtime.AgentEventListener;
import com.agentfoundry.runtime.AgentExecutionContext;
import com.agentfoundry.runtime.AgentExecutor;
import com.agentfoundry.runtime.AgentExecutorRegistry;
import com.agentfoundry.runtime.AgentRunResult;
import com.agentfoundry.runtime.AgentRunStatus;
import com.agentfoundry.runtime.AgentRuntimeType;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;

@Service
public class SessionDispatcher {

    private static final Logger log = LoggerFactory.getLogger(SessionDispatcher.class);

    private final SessionSerialExecutor serialExecutor;
    private final SessionContextLoader contextLoader;
    private final AgentExecutorRegistry executorRegistry;
    private final McpToolRouter mcpToolRouter;
    private final AgentMapper agentMapper;
    private final LlmModelMapper modelMapper;
    private final LlmProviderMapper providerMapper;
    private final ChatSessionMapper sessionMapper;
    private final ChatMessageMapper messageMapper;
    private final AgentRunMapper runMapper;
    private final ConcurrentHashMap<Long, CancellationToken> activeRunTokens = new ConcurrentHashMap<>();

    public SessionDispatcher(
            SessionSerialExecutor serialExecutor,
            SessionContextLoader contextLoader,
            AgentExecutorRegistry executorRegistry,
            McpToolRouter mcpToolRouter,
            AgentMapper agentMapper,
            LlmModelMapper modelMapper,
            LlmProviderMapper providerMapper,
            ChatSessionMapper sessionMapper,
            ChatMessageMapper messageMapper,
            AgentRunMapper runMapper
    ) {
        this.serialExecutor = serialExecutor;
        this.contextLoader = contextLoader;
        this.executorRegistry = executorRegistry;
        this.mcpToolRouter = mcpToolRouter;
        this.agentMapper = agentMapper;
        this.modelMapper = modelMapper;
        this.providerMapper = providerMapper;
        this.sessionMapper = sessionMapper;
        this.messageMapper = messageMapper;
        this.runMapper = runMapper;
    }

    public SessionExecutionHandle dispatch(
            InboundMessage inbound,
            AgentEventListener listener,
            CancellationToken cancellationToken
    ) {
        if (inbound == null || inbound.sessionKey() == null || inbound.sessionKey().isBlank()) {
            throw new BizException(ErrorCode.BAD_REQUEST, "sessionKey 不能为空");
        }
        if (inbound.agentId() == null) {
            throw new BizException(ErrorCode.BAD_REQUEST, "agentId 不能为空");
        }
        if (inbound.content() == null || inbound.content().isBlank()) {
            throw new BizException(ErrorCode.BAD_REQUEST, "消息内容不能为空");
        }

        AgentEntity agent = validateAgentReady(inbound.agentId());
        ChatSessionEntity session = resolveOrCreateSession(inbound);

        AgentRunEntity run = new AgentRunEntity();
        run.setSessionId(session.getId());
        run.setAgentId(agent.getId());
        run.setModelId(agent.getModelId());
        run.setChannelId(inbound.channelId());
        run.setStatus(AgentRunStatus.QUEUED.name());
        run.setStepsCount(0);
        run.setToolCallsCount(0);
        run.setPromptTokens(0);
        run.setCompletionTokens(0);
        runMapper.insert(run);

        CancellationToken token = cancellationToken != null ? cancellationToken : new CancellationToken();
        AgentEventListener effectiveListener = listener != null ? listener : AgentEventListener.NOOP;
        CompletableFuture<AgentRunResult> future = new CompletableFuture<>();
        activeRunTokens.put(run.getId(), token);

        boolean accepted = serialExecutor.submit(inbound.sessionKey(), () -> {
            long started = System.nanoTime();
            try {
                AgentRunResult result = executeQueuedRun(run.getId(), session, inbound, effectiveListener, token);
                future.complete(result);
            } catch (Throwable ex) {
                long durationMs = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started);
                future.complete(finishUnexpectedFailure(run.getId(), effectiveListener, durationMs, ex));
            } finally {
                activeRunTokens.remove(run.getId());
            }
        });

        if (!accepted) {
            activeRunTokens.remove(run.getId());
            String reason = "当前排队请求过多，请稍后再试";
            runMapper.updateFinished(
                    run.getId(),
                    AgentRunStatus.FAILED.name(),
                    0, 0, 0, 0,
                    reason,
                    LocalDateTime.now(ZoneOffset.UTC),
                    0L
            );
            safeEmit(effectiveListener, new AgentEvent.RunFailed(run.getId(), "QUEUE_FULL", reason));
            throw new BizException(ErrorCode.CONFLICT, reason);
        }

        return new SessionExecutionHandle(run.getId(), session.getId(), session.getSessionKey(), token, future);
    }

    public boolean cancelRun(long runId) {
        CancellationToken token = activeRunTokens.get(runId);
        if (token == null) {
            return false;
        }
        token.cancel();
        return true;
    }

    private AgentRunResult executeQueuedRun(
            long runId,
            ChatSessionEntity session,
            InboundMessage inbound,
            AgentEventListener listener,
            CancellationToken token
    ) {
        LocalDateTime startedAt = LocalDateTime.now(ZoneOffset.UTC);
        if (token.isCancelled()) {
            runMapper.updateFinished(
                    runId, AgentRunStatus.FAILED.name(), 0, 0, 0, 0,
                    "运行已取消", startedAt, 0L
            );
            safeEmit(listener, new AgentEvent.RunFailed(runId, "CANCELLED", "运行已停止"));
            return new AgentRunResult(runId, AgentRunStatus.FAILED, "", 0, 0, 0, 0, "运行已取消", 0L);
        }

        // Reload latest Agent / Model / Provider config so edits take effect immediately on next Run
        AgentEntity agent = agentMapper.findById(inbound.agentId());
        if (agent == null || !Boolean.TRUE.equals(agent.getEnabled())) {
            return failConfigError(runId, "目标 Agent 不存在或已禁用", startedAt, listener);
        }
        AgentRuntimeType runtimeType = AgentRuntimeType.fromCode(agent.getRuntimeType());
        LlmModelEntity model = agent.getModelId() != null ? modelMapper.findById(agent.getModelId()) : null;
        if (runtimeType == AgentRuntimeType.NATIVE && (model == null || !Boolean.TRUE.equals(model.getEnabled()))) {
            return failConfigError(runId, "Agent 绑定的模型不存在或已禁用", startedAt, listener);
        }
        LlmProviderEntity provider = model != null ? providerMapper.findById(model.getProviderId()) : null;
        if (runtimeType == AgentRuntimeType.NATIVE && (provider == null || !Boolean.TRUE.equals(provider.getEnabled()))) {
            return failConfigError(runId, "模型所属厂商不存在或已禁用", startedAt, listener);
        }

        // Load history BEFORE persisting the current USER message so history stays clean
        int windowSize = agent.getHistoryWindowSize() != null ? agent.getHistoryWindowSize() : 20;
        List<LlmMessage> history = contextLoader.loadHistory(session.getId(), windowSize, inbound.chatType());

        ChatMessageEntity userMessage = new ChatMessageEntity();
        userMessage.setSessionId(session.getId());
        userMessage.setRunId(runId);
        userMessage.setInboundMessageId(inbound.inboundMessageId());
        userMessage.setRole("USER");
        userMessage.setSenderId(inbound.senderId());
        userMessage.setSenderName(inbound.senderName());
        userMessage.setContent(inbound.content().trim());
        userMessage.setIsToolError(false);
        messageMapper.insert(userMessage);

        runMapper.updateRunning(runId, userMessage.getId(), model != null ? model.getId() : null, startedAt);
        sessionMapper.touchLastActive(session.getId(), startedAt);
        if (session.getTitle() == null || session.getTitle().isBlank()) {
            String autoTitle = buildAutoTitle(inbound.content().trim());
            sessionMapper.updateTitle(session.getId(), autoTitle);
            session.setTitle(autoTitle);
        }

        safeEmit(listener, new AgentEvent.RunStarted(runId, session.getId()));

        ToolRegistry toolRegistry = mcpToolRouter.buildRegistryForAgent(agent.getId());
        String currentPrompt = SessionContextLoader.formatUserPrompt(
                inbound.chatType(), inbound.senderName(), inbound.content().trim()
        );
        AgentExecutionContext context = new AgentExecutionContext(
                runId,
                session.getId(),
                session.getSessionKey(),
                agent,
                model,
                provider,
                history,
                currentPrompt,
                toolRegistry,
                startedAt
        );

        AgentExecutor executor = executorRegistry.getExecutor(runtimeType);
        AgentRunResult result = executor.execute(context, listener, token);
        // The executor has already persisted and emitted the terminal status.
        try {
            sessionMapper.touchLastActive(session.getId(), LocalDateTime.now(ZoneOffset.UTC));
        } catch (RuntimeException ex) {
            log.warn("Failed to refresh session activity: runId={}, type={}", runId, ex.getClass().getName());
        }
        return result;
    }

    private AgentRunResult finishUnexpectedFailure(long runId, AgentEventListener listener, long durationMs, Throwable cause) {
        log.error("Session run failed unexpectedly: runId={}, type={}", runId, cause.getClass().getName());
        String message = "任务执行异常，请稍后重试";
        try {
            runMapper.updateFinished(runId, AgentRunStatus.FAILED.name(), 0, 0, 0, 0,
                    message, LocalDateTime.now(ZoneOffset.UTC), durationMs);
        } catch (RuntimeException ex) {
            log.error("Failed to persist run failure: runId={}, type={}", runId, ex.getClass().getName());
        } finally {
            safeEmit(listener, new AgentEvent.RunFailed(runId, "INTERNAL_ERROR", message));
        }
        return new AgentRunResult(runId, AgentRunStatus.FAILED, "", 0, 0, 0, 0, message, durationMs);
    }

    private AgentRunResult failConfigError(
            long runId,
            String message,
            LocalDateTime now,
            AgentEventListener listener
    ) {
        runMapper.updateFinished(runId, AgentRunStatus.FAILED.name(), 0, 0, 0, 0, message, now, 0L);
        safeEmit(listener, new AgentEvent.RunFailed(runId, "CONFIGURATION_ERROR", message));
        return new AgentRunResult(runId, AgentRunStatus.FAILED, "", 0, 0, 0, 0, message, 0L);
    }

    private AgentEntity validateAgentReady(long agentId) {
        AgentEntity agent = agentMapper.findById(agentId);
        if (agent == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "Agent 不存在: id=" + agentId);
        }
        if (!Boolean.TRUE.equals(agent.getEnabled())) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "Agent 已被禁用，无法执行对话");
        }
        AgentRuntimeType runtimeType = AgentRuntimeType.fromCode(agent.getRuntimeType());
        if (runtimeType == AgentRuntimeType.NATIVE) {
            if (agent.getModelId() == null) {
                throw new BizException(ErrorCode.CONFIGURATION_ERROR, "Agent 未绑定模型，请先配置模型");
            }
            LlmModelEntity model = modelMapper.findById(agent.getModelId());
            if (model == null || !Boolean.TRUE.equals(model.getEnabled())) {
                throw new BizException(ErrorCode.CONFIGURATION_ERROR, "Agent 绑定的模型不存在或已禁用");
            }
            LlmProviderEntity provider = providerMapper.findById(model.getProviderId());
            if (provider == null || !Boolean.TRUE.equals(provider.getEnabled())) {
                throw new BizException(ErrorCode.CONFIGURATION_ERROR, "模型所属厂商不存在或已禁用");
            }
        }
        return agent;
    }

    private ChatSessionEntity resolveOrCreateSession(InboundMessage inbound) {
        if (inbound.sourceType() == SessionSourceType.PLAYGROUND) {
            String prefix = "PLAYGROUND:" + inbound.agentId() + ":";
            if (!inbound.sessionKey().startsWith(prefix) || inbound.sessionKey().substring(prefix.length()).isBlank()) {
                throw new BizException(ErrorCode.BAD_REQUEST, "调试会话与当前 Agent 不匹配");
            }
        } else {
            String expected = InboundMessage.channelSessionKey(inbound.channelId(), inbound.agentId(),
                    inbound.chatType(), inbound.senderId(), inbound.externalChatId());
            if (!expected.equals(inbound.sessionKey())) {
                throw new BizException(ErrorCode.BAD_REQUEST, "渠道会话与当前消息不匹配");
            }
        }
        ChatSessionEntity existing = sessionMapper.findBySessionKey(inbound.sessionKey());
        if (existing != null) {
            if (!inbound.sourceType().name().equals(existing.getSourceType())
                    || !inbound.agentId().equals(existing.getAgentId())) {
                throw new BizException(ErrorCode.BAD_REQUEST, "会话来源或所属 Agent 不匹配");
            }
            return existing;
        }
        ChatSessionEntity created = new ChatSessionEntity();
        created.setSessionKey(inbound.sessionKey());
        created.setSourceType(inbound.sourceType().name());
        created.setChannelId(inbound.channelId());
        created.setAgentId(inbound.agentId());
        created.setChatType(inbound.chatType().name());
        created.setExternalChatId(inbound.externalChatId());
        created.setExternalUserId(inbound.externalUserId());
        created.setTitle(inbound.sessionTitle());
        created.setLastActiveAt(LocalDateTime.now(ZoneOffset.UTC));
        sessionMapper.insert(created);
        return created;
    }

    private static String buildAutoTitle(String text) {
        String singleLine = text.replaceAll("\\s+", " ").trim();
        return singleLine.length() > 40 ? singleLine.substring(0, 40) + "..." : singleLine;
    }

    private static void safeEmit(AgentEventListener listener, AgentEvent event) {
        try {
            listener.onEvent(event);
        } catch (RuntimeException ex) {
            log.debug("Failed to emit event {}: {}", event.eventType(), ex.getMessage());
        }
    }
}
