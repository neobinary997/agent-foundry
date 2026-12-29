package com.agentfoundry.session;

import com.agentfoundry.agent.AgentDirectory;
import com.agentfoundry.agent.AgentRuntimeSpec;
import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.common.concurrent.KeyedSerialExecutor;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.gateway.LlmMessage;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.ResolvedChatModel;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.ToolRegistry;
import com.agentfoundry.runtime.AgentEvent;
import com.agentfoundry.runtime.AgentEventListener;
import com.agentfoundry.runtime.AgentExecutionContext;
import com.agentfoundry.runtime.AgentExecutor;
import com.agentfoundry.runtime.AgentExecutorRegistry;
import com.agentfoundry.runtime.AgentRunResult;
import com.agentfoundry.runtime.AgentRunSpec;
import com.agentfoundry.runtime.AgentRunStatus;
import com.agentfoundry.runtime.AgentRuntimeType;
import com.agentfoundry.runtime.ModelEndpoint;
import com.agentfoundry.runtime.RunFailureCode;
import com.agentfoundry.runtime.RunRecorder;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Objects;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;

@Service
final class DefaultSessionDispatcher implements MessageDispatcher, PlaygroundRunCanceller {

    private static final Logger log = LoggerFactory.getLogger(DefaultSessionDispatcher.class);

    private final KeyedSerialExecutor serialExecutor;
    private final SessionContextLoader contextLoader;
    private final AgentExecutorRegistry executorRegistry;
    private final McpToolRouter mcpToolRouter;
    private final AgentDirectory agentDirectory;
    private final LlmModelDirectory modelDirectory;
    private final ChatSessionMapper sessionMapper;
    private final ChatMessageMapper messageMapper;
    private final AgentRunMapper runMapper;
    private final RunRegistration registration;

    private record ActiveRun(Long ownerUserId, Long sessionId, Long agentId, CancellationToken token) {}

    private record Handle(
            long runId,
            long sessionId,
            String sessionKey,
            CancellationToken cancellationToken,
            CompletableFuture<DispatchOutcome> future
    ) implements DispatchHandle {
        @Override
        public void cancel() {
            cancellationToken.cancel();
        }

        @Override
        public CompletionStage<DispatchOutcome> completion() {
            return future;
        }
    }

    private final ConcurrentHashMap<Long, ActiveRun> activeRuns = new ConcurrentHashMap<>();

    DefaultSessionDispatcher(
            KeyedSerialExecutor serialExecutor,
            SessionContextLoader contextLoader,
            AgentExecutorRegistry executorRegistry,
            McpToolRouter mcpToolRouter,
            AgentDirectory agentDirectory,
            LlmModelDirectory modelDirectory,
            ChatSessionMapper sessionMapper,
            ChatMessageMapper messageMapper,
            AgentRunMapper runMapper,
            RunRegistration registration
    ) {
        this.serialExecutor = serialExecutor;
        this.contextLoader = contextLoader;
        this.executorRegistry = executorRegistry;
        this.mcpToolRouter = mcpToolRouter;
        this.agentDirectory = agentDirectory;
        this.modelDirectory = modelDirectory;
        this.sessionMapper = sessionMapper;
        this.messageMapper = messageMapper;
        this.runMapper = runMapper;
        this.registration = registration;
    }

    @Override
    public DispatchHandle dispatch(
            InboundMessage inbound,
            AgentEventListener listener,
            CancellationToken cancellationToken
    ) {
        if (inbound == null) {
            throw new BizException(ErrorCode.BAD_REQUEST, "入站消息不能为空");
        }
        if (inbound.agentId() == null) {
            throw new BizException(ErrorCode.BAD_REQUEST, "agentId 不能为空");
        }
        if (inbound.content() == null || inbound.content().isBlank()) {
            throw new BizException(ErrorCode.BAD_REQUEST, "消息内容不能为空");
        }

        ChatSessionEntity session = resolveSession(inbound);
        AgentRuntimeSpec agent = validateAgentReady(inbound.agentId());
        if (session == null) {
            session = createSession(inbound);
        }
        return enqueue(inbound, listener, cancellationToken, session, agent);
    }

    private DispatchHandle enqueue(
            InboundMessage inbound,
            AgentEventListener listener,
            CancellationToken cancellationToken,
            ChatSessionEntity session,
            AgentRuntimeSpec agent
    ) {
        AgentRunEntity run = new AgentRunEntity();
        run.setSessionId(session.getId());
        run.setAgentId(agent.id());
        run.setModelId(agent.modelId());
        run.setChannelId(channelIdOf(inbound));
        run.setOwnerUserId(ownerUserIdOf(inbound));
        run.setStatus(AgentRunStatus.QUEUED.name());
        run.setStepsCount(0);
        run.setToolCallsCount(0);
        run.setPromptTokens(0);
        run.setCompletionTokens(0);
        registration.register(session.getSessionKey(), run);

        CancellationToken token = cancellationToken != null ? cancellationToken : new CancellationToken();
        AgentEventListener effectiveListener = listener != null ? listener : AgentEventListener.NOOP;
        CompletableFuture<DispatchOutcome> future = new CompletableFuture<>();
        activeRuns.put(run.getId(), new ActiveRun(run.getOwnerUserId(), session.getId(), agent.id(), token));

        long enqueued = System.nanoTime();
        Runnable task = () -> {
            long started = System.nanoTime();
            long queueMs = TimeUnit.NANOSECONDS.toMillis(started - enqueued);
            log.debug("Run {} dequeued, queueMs={}", run.getId(), queueMs);
            try {
                DispatchOutcome outcome = executeQueuedRun(run.getId(), session, inbound, effectiveListener, token, queueMs);
                future.complete(outcome);
            } catch (Throwable ex) {
                long durationMs = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started);
                future.complete(finishUnexpectedFailure(run.getId(), effectiveListener, durationMs, ex));
            } finally {
                activeRuns.remove(run.getId());
            }
        };

        if (!serialExecutor.submit(session.getSessionKey(), task)) {
            activeRuns.remove(run.getId());
            String reason = "当前排队请求过多，请稍后再试";
            runMapper.updateFinished(
                    run.getId(),
                    AgentRunStatus.FAILED.name(),
                    0, 0, 0, 0,
                    reason,
                    LocalDateTime.now(ZoneOffset.UTC),
                    0L
            );
            safeEmit(effectiveListener, new AgentEvent.RunFailed(run.getId(), RunFailureCode.QUEUE_FULL, reason));
            throw new BizException(ErrorCode.CONFLICT, reason);
        }

        // remove() and the worker's poll() are mutually exclusive. Only the winner finalizes the Run.
        Runnable dequeue = () -> {
            if (serialExecutor.remove(session.getSessionKey(), task)) task.run();
        };
        token.onCancel(dequeue);
        future.whenComplete((outcome, failure) -> token.removeOnCancel(dequeue));

        return new Handle(run.getId(), session.getId(), session.getSessionKey(), token, future);
    }

    @Override
    public boolean cancelPlaygroundRun(long runId, long ownerUserId) {
        AgentRunEntity run = runMapper.findVisibleById(runId, ownerUserId, List.of());
        if (run == null || run.getChannelId() != null || !Objects.equals(run.getOwnerUserId(), ownerUserId)
                || !SessionSourceType.PLAYGROUND.name().equals(run.getSessionSourceType())) {
            throw new BizException(ErrorCode.NOT_FOUND, "运行记录不存在");
        }
        ActiveRun active = activeRuns.get(runId);
        if (active == null) return false;
        if (!Objects.equals(active.ownerUserId(), ownerUserId) || !active.sessionId().equals(run.getSessionId())
                || !active.agentId().equals(run.getAgentId())) {
            throw new BizException(ErrorCode.NOT_FOUND, "运行记录不存在");
        }
        active.token().cancel();
        return true;
    }

    private DispatchOutcome executeQueuedRun(
            long runId,
            ChatSessionEntity session,
            InboundMessage inbound,
            AgentEventListener listener,
            CancellationToken token,
            long queueMs
    ) {
        LocalDateTime startedAt = LocalDateTime.now(ZoneOffset.UTC);
        if (token.isCancelled()) {
            runMapper.updateFinished(
                    runId, AgentRunStatus.FAILED.name(), 0, 0, 0, 0,
                    "运行已取消", startedAt, 0L
            );
            safeEmit(listener, new AgentEvent.RunFailed(runId, RunFailureCode.CANCELLED, "运行已停止"));
            return DispatchOutcome.failed(runId, AgentRunStatus.FAILED.name(), "运行已取消");
        }

        // Reload latest Agent / Model / Provider config so edits take effect immediately on next Run
        AgentRuntimeSpec agent = agentDirectory.findRuntimeSpec(inbound.agentId()).orElse(null);
        if (agent == null || !agent.enabled()) {
            return failConfigError(runId, "目标 Agent 不存在或已禁用", startedAt, listener);
        }
        AgentRuntimeType runtimeType = AgentRuntimeType.fromCode(agent.runtimeType());
        ResolvedChatModel resolvedModel = null;
        if (runtimeType == AgentRuntimeType.NATIVE) {
            if (agent.modelId() == null) {
                return failConfigError(runId, "Agent 须绑定已启用的对话模型", startedAt, listener);
            }
            try {
                resolvedModel = modelDirectory.resolveEnabledChatModel(agent.modelId(), agent.usesKnowledgeTool());
            } catch (BizException ex) {
                return failConfigError(runId, ex.getMessage(), startedAt, listener);
            }
        }

        // Load history BEFORE persisting the current USER message so history stays clean
        int windowSize = agent.historyWindowSize() > 0 ? agent.historyWindowSize() : 20;
        List<LlmMessage> history = contextLoader.loadHistory(
                session.getId(), windowSize, inbound.chatType(), ownerUserIdOf(inbound));

        ChatMessageEntity userMessage = new ChatMessageEntity();
        userMessage.setSessionId(session.getId());
        userMessage.setRunId(runId);
        userMessage.setInboundMessageId(inboundMessageIdOf(inbound));
        userMessage.setRole("USER");
        userMessage.setSenderId(senderIdOf(inbound));
        userMessage.setSenderName(inbound.senderName());
        userMessage.setContent(inbound.content().trim());
        userMessage.setIsToolError(false);
        messageMapper.insert(userMessage);

        runMapper.updateRunning(runId, userMessage.getId(), resolvedModel != null ? resolvedModel.modelId() : null, startedAt);
        sessionMapper.touchLastActive(session.getId(), startedAt);
        if (session.getTitle() == null || session.getTitle().isBlank()) {
            String autoTitle = buildAutoTitle(inbound.content().trim());
            sessionMapper.updateTitle(session.getId(), autoTitle);
            session.setTitle(autoTitle);
        }

        safeEmit(listener, new AgentEvent.RunStarted(runId, session.getId(), queueMs));

        ToolRegistry toolRegistry = mcpToolRouter.buildRegistry(agent.mcpBindings());
        String currentPrompt = SessionContextLoader.formatUserPrompt(
                inbound.chatType(), inbound.senderName(), inbound.content().trim()
        );
        AgentRunSpec runSpec = new AgentRunSpec(
                agent.id(),
                agent.systemPrompt(),
                agent.temperature(),
                agent.maxTokens(),
                agent.maxSteps(),
                agent.runTimeoutSeconds(),
                agent.toolResultMaxChars(),
                agent.knowledgeBaseIds(),
                agent.knowledgeMode(),
                agent.knowledgeTopK(),
                agent.knowledgeMinScore(),
                agent.knowledgeMaxChars(),
                agent.lowReasoningEffort() && resolvedModel != null && resolvedModel.supportReasoning()
        );
        ModelEndpoint modelEndpoint = resolvedModel == null ? null : new ModelEndpoint(
                resolvedModel.protocol(),
                resolvedModel.baseUrl(),
                resolvedModel.apiKey(),
                resolvedModel.extraHeaders(),
                resolvedModel.modelCode(),
                resolvedModel.contextWindow(),
                resolvedModel.maxOutputTokens(),
                resolvedModel.timeoutSeconds(),
                resolvedModel.supportTools()
        );
        AgentExecutionContext context = new AgentExecutionContext(
                runId,
                session.getId(),
                session.getSessionKey(),
                runSpec,
                modelEndpoint,
                history,
                currentPrompt,
                inbound.content().trim(),
                toolRegistry,
                createRunRecorder(),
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
        return toOutcome(result);
    }

    private static DispatchOutcome toOutcome(AgentRunResult result) {
        if (result.status() == AgentRunStatus.COMPLETED) {
            return DispatchOutcome.completed(result.runId(), result.finalText());
        }
        return DispatchOutcome.failed(result.runId(), result.status().name(), result.errorMessage());
    }

    private DispatchOutcome finishUnexpectedFailure(long runId, AgentEventListener listener, long durationMs, Throwable cause) {
        log.error("Session run failed unexpectedly: runId={}, type={}", runId, cause.getClass().getName());
        String message = "任务执行异常，请稍后重试";
        try {
            runMapper.updateFinished(runId, AgentRunStatus.FAILED.name(), 0, 0, 0, 0,
                    message, LocalDateTime.now(ZoneOffset.UTC), durationMs);
        } catch (RuntimeException ex) {
            log.error("Failed to persist run failure: runId={}, type={}", runId, ex.getClass().getName());
        } finally {
            safeEmit(listener, new AgentEvent.RunFailed(runId, RunFailureCode.INTERNAL_ERROR, message));
        }
        return DispatchOutcome.failed(runId, AgentRunStatus.FAILED.name(), message);
    }

    private DispatchOutcome failConfigError(
            long runId,
            String message,
            LocalDateTime now,
            AgentEventListener listener
    ) {
        runMapper.updateFinished(runId, AgentRunStatus.FAILED.name(), 0, 0, 0, 0, message, now, 0L);
        safeEmit(listener, new AgentEvent.RunFailed(runId, RunFailureCode.CONFIGURATION_ERROR, message));
        return DispatchOutcome.failed(runId, AgentRunStatus.FAILED.name(), message);
    }

    private RunRecorder createRunRecorder() {
        return new RunRecorder() {
            @Override
            public void recordAssistantMessage(
                    long sessionId, long runId, String content, String reasoningContent, String toolCallsJson
            ) {
                ChatMessageEntity msg = new ChatMessageEntity();
                msg.setSessionId(sessionId);
                msg.setRunId(runId);
                msg.setRole("ASSISTANT");
                msg.setContent(content);
                msg.setReasoningContent(reasoningContent);
                msg.setToolCallsJson(toolCallsJson);
                msg.setIsToolError(false);
                messageMapper.insert(msg);
            }

            @Override
            public void recordToolMessage(
                    long sessionId, long runId, String toolCallId, String toolName, String content, boolean isError
            ) {
                ChatMessageEntity msg = new ChatMessageEntity();
                msg.setSessionId(sessionId);
                msg.setRunId(runId);
                msg.setRole("TOOL");
                msg.setToolCallId(toolCallId);
                msg.setToolName(toolName);
                msg.setContent(content);
                msg.setIsToolError(isError);
                messageMapper.insert(msg);
            }

            @Override
            public void recordKnowledgeTrace(long runId, String traceJson) {
                runMapper.updateKnowledge(runId, traceJson);
            }

            @Override
            public void recordRunFinished(
                    long runId, AgentRunStatus status, int stepsCount, int toolCallsCount,
                    int promptTokens, int completionTokens, String errorMessage,
                    LocalDateTime finishedAt, long durationMs
            ) {
                runMapper.updateFinished(runId, status.name(), stepsCount, toolCallsCount,
                        promptTokens, completionTokens, errorMessage, finishedAt, durationMs);
            }
        };
    }

    private AgentRuntimeSpec validateAgentReady(long agentId) {
        AgentRuntimeSpec agent = agentDirectory.findRuntimeSpec(agentId).orElse(null);
        if (agent == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "Agent 不存在: id=" + agentId);
        }
        if (!agent.enabled()) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "Agent 已被禁用，无法执行对话");
        }
        AgentRuntimeType runtimeType = AgentRuntimeType.fromCode(agent.runtimeType());
        if (runtimeType == AgentRuntimeType.NATIVE) {
            if (agent.modelId() == null) {
                throw new BizException(ErrorCode.CONFIGURATION_ERROR, "Agent 未绑定模型，请先配置模型");
            }
            String error = modelDirectory.checkChatModelReady(agent.modelId(), agent.usesKnowledgeTool());
            if (error != null) {
                throw new BizException(ErrorCode.CONFIGURATION_ERROR, error);
            }
        }
        return agent;
    }

    private ChatSessionEntity resolveSession(InboundMessage inbound) {
        return switch (inbound) {
            case InboundMessage.PlaygroundInbound pg -> {
                if (pg.ownerUserId() == null) {
                    throw new BizException(ErrorCode.BAD_REQUEST, "调试会话归属无效");
                }
                if (pg.sessionKey() != null && pg.sessionKey().isBlank()) {
                    throw new BizException(ErrorCode.BAD_REQUEST, "sessionKey 不能为空");
                }
                // 只允许服务端分配新键，不能用客户端指定的键重建已删除或不可见的会话。
                if (pg.sessionKey() == null) {
                    yield null;
                }
                var session = sessionMapper.findPlaygroundSession(pg.sessionKey(), pg.ownerUserId());
                if (session == null || !pg.agentId().equals(session.getAgentId())
                        || !pg.ownerUserId().equals(session.getOwnerUserId()) || session.getChannelId() != null
                        || !SessionSourceType.PLAYGROUND.name().equals(session.getSourceType())) {
                    throw new BizException(ErrorCode.NOT_FOUND, "Playground 会话不存在");
                }
                yield session;
            }
            case InboundMessage.ChannelInbound ch -> {
                String sessionKey = InboundMessage.channelSessionKey(
                        ch.channelId(), ch.agentId(), ch.chatType(), ch.senderId(), ch.externalChatId());
                ChatSessionEntity existing = sessionMapper.findBySessionKey(sessionKey);
                if (existing != null && (!SessionSourceType.CHANNEL.name().equals(existing.getSourceType())
                        || !ch.agentId().equals(existing.getAgentId()) || existing.getOwnerUserId() != null
                        || !ch.channelId().equals(existing.getChannelId()))) {
                    throw new BizException(ErrorCode.BAD_REQUEST, "会话来源或所属 Agent 不匹配");
                }
                yield existing;
            }
        };
    }

    private ChatSessionEntity createSession(InboundMessage inbound) {
        ChatSessionEntity created = new ChatSessionEntity();
        switch (inbound) {
            case InboundMessage.PlaygroundInbound pg -> {
                created.setSessionKey(InboundMessage.newPlaygroundKey(pg.agentId()));
                created.setSourceType(SessionSourceType.PLAYGROUND.name());
                created.setChannelId(null);
                created.setOwnerUserId(pg.ownerUserId());
                created.setAgentId(pg.agentId());
                created.setChatType(ChatType.PLAYGROUND.name());
                created.setExternalChatId(null);
                created.setExternalUserId(null);
                created.setTitle(null);
            }
            case InboundMessage.ChannelInbound ch -> {
                created.setSessionKey(InboundMessage.channelSessionKey(
                        ch.channelId(), ch.agentId(), ch.chatType(), ch.senderId(), ch.externalChatId()));
                created.setSourceType(SessionSourceType.CHANNEL.name());
                created.setChannelId(ch.channelId());
                created.setOwnerUserId(null);
                created.setAgentId(ch.agentId());
                created.setChatType(ch.chatType().name());
                created.setExternalChatId(ch.externalChatId());
                created.setExternalUserId(ch.chatType() == ChatType.DM ? ch.senderId() : null);
                created.setTitle(ch.senderName());
            }
        }
        created.setLastActiveAt(LocalDateTime.now(ZoneOffset.UTC));
        sessionMapper.insert(created);
        return created;
    }

    private static Long channelIdOf(InboundMessage inbound) {
        return inbound instanceof InboundMessage.ChannelInbound ch ? ch.channelId() : null;
    }

    private static Long ownerUserIdOf(InboundMessage inbound) {
        return inbound instanceof InboundMessage.PlaygroundInbound pg ? pg.ownerUserId() : null;
    }

    private static Long inboundMessageIdOf(InboundMessage inbound) {
        return inbound instanceof InboundMessage.ChannelInbound ch ? ch.inboundMessageId() : null;
    }

    private static String senderIdOf(InboundMessage inbound) {
        return switch (inbound) {
            case InboundMessage.ChannelInbound ch -> ch.senderId();
            case InboundMessage.PlaygroundInbound pg -> Long.toString(pg.ownerUserId());
        };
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
