package com.agentfoundry.session;

import com.agentfoundry.assembly.AgentRunner;
import com.agentfoundry.assembly.RunInput;
import com.agentfoundry.common.concurrent.KeyedSerialExecutor;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.runtime.api.AgentEvent;
import com.agentfoundry.runtime.api.AgentEventListener;
import com.agentfoundry.runtime.api.AgentRunResult;
import com.agentfoundry.runtime.api.AgentRunStatus;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.RunFailureCode;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import tools.jackson.databind.ObjectMapper;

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

    private static final Logger metrics = LoggerFactory.getLogger("run.metrics");

    private final KeyedSerialExecutor serialExecutor;
    private final SessionContextLoader contextLoader;
    private final AgentRunner runner;
    private final ObjectMapper json;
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
            AgentRunner runner,
            ObjectMapper json,
            ChatSessionMapper sessionMapper,
            ChatMessageMapper messageMapper,
            AgentRunMapper runMapper,
            RunRegistration registration
    ) {
        this.serialExecutor = serialExecutor;
        this.contextLoader = contextLoader;
        this.runner = runner;
        this.json = json;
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

        long submitted = System.nanoTime();
        ChatSessionEntity session = resolveSession(inbound);
        long modelId = runner.admit(inbound.agentId());
        if (session == null) {
            session = createSession(inbound);
        }
        return enqueue(inbound, listener, cancellationToken, session, modelId, submitted);
    }

    private DispatchHandle enqueue(
            InboundMessage inbound,
            AgentEventListener listener,
            CancellationToken cancellationToken,
            ChatSessionEntity session,
            long modelId,
            long submitted
    ) {
        AgentRunEntity run = new AgentRunEntity();
        run.setSessionId(session.getId());
        run.setAgentId(inbound.agentId());
        run.setModelId(modelId);
        run.setChannelId(channelIdOf(inbound));
        run.setOwnerUserId(ownerUserIdOf(inbound));
        run.setStatus("QUEUED");
        run.setStepsCount(0);
        run.setToolCallsCount(0);
        run.setPromptTokens(0);
        run.setCompletionTokens(0);
        registration.register(session.getSessionKey(), run);

        CancellationToken token = cancellationToken != null ? cancellationToken : new CancellationToken();
        AgentEventListener target = listener != null ? listener : AgentEventListener.NOOP;
        AgentEventListener effectiveListener = metrics.isDebugEnabled() ? event -> {
            if (event instanceof AgentEvent.RunCompleted || event instanceof AgentEvent.RunFailed) {
                metrics.debug("RUN_METRIC {\"run\":{},\"kind\":\"dispatch\",\"us\":{},\"succeeded\":{}}",
                        run.getId(), TimeUnit.NANOSECONDS.toMicros(System.nanoTime() - submitted),
                        event instanceof AgentEvent.RunCompleted);
            }
            target.onEvent(event);
        } : target;
        CompletableFuture<DispatchOutcome> future = new CompletableFuture<>();
        activeRuns.put(run.getId(), new ActiveRun(run.getOwnerUserId(), session.getId(), inbound.agentId(), token));

        long enqueued = System.nanoTime();
        Runnable task = () -> {
            long started = System.nanoTime();
            long queueMs = TimeUnit.NANOSECONDS.toMillis(started - enqueued);
            log.debug("Run {} dequeued, queueMs={}", run.getId(), queueMs);
            if (metrics.isDebugEnabled()) {
                metrics.debug("RUN_METRIC {\"run\":{},\"kind\":\"queue\",\"beforeUs\":{},\"us\":{}}", run.getId(),
                        TimeUnit.NANOSECONDS.toMicros(enqueued - submitted), TimeUnit.NANOSECONDS.toMicros(started - enqueued));
            }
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
            safeEmit(effectiveListener, new AgentEvent.RunFailed(run.getId(), "QUEUE_FULL", reason));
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

        AgentRunner.PreparedRun prepared;
        try {
            prepared = runner.prepare(inbound.agentId());
        } catch (BizException ex) {
            return failConfigError(runId, ex.getMessage(), startedAt, listener);
        }

        // Load history before the current USER message, after the previous turn completed.
        int windowSize = prepared.historyWindowSize() > 0 ? prepared.historyWindowSize() : 20;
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

        runMapper.updateRunning(runId, userMessage.getId(), prepared.modelId(), startedAt);
        sessionMapper.touchLastActive(session.getId(), startedAt);
        if (session.getTitle() == null || session.getTitle().isBlank()) {
            String autoTitle = buildAutoTitle(inbound.content().trim());
            sessionMapper.updateTitle(session.getId(), autoTitle);
            session.setTitle(autoTitle);
        }

        safeEmit(listener, new RunStarted(runId, session.getId(), queueMs));

        String question = inbound.content().trim();
        String prompt = SessionContextLoader.formatUserPrompt(inbound.chatType(), inbound.senderName(), question);
        var recorder = new SessionRunRecorder(session.getId(), runId, messageMapper, runMapper, json);
        var input = new RunInput(runId, history, prompt, question, recorder, recorder::recordKnowledgeTrace);
        var result = prepared.execution().execute(input, listener, token);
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
        safeEmit(listener, new AgentEvent.RunFailed(runId, ErrorCode.CONFIGURATION_ERROR.name(), message));
        return DispatchOutcome.failed(runId, AgentRunStatus.FAILED.name(), message);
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
            log.debug("Failed to emit event {}: {}", event.eventType(), ex.getClass().getSimpleName());
        }
    }
}
