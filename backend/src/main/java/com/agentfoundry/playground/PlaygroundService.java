package com.agentfoundry.playground;

import com.agentfoundry.admin.dto.ChatMessageView;
import com.agentfoundry.admin.service.AgentRunAdminService;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.gateway.CancellationToken;
import com.agentfoundry.persistence.entity.AgentEntity;
import com.agentfoundry.persistence.entity.ChatSessionEntity;
import com.agentfoundry.persistence.mapper.AgentMapper;
import com.agentfoundry.persistence.mapper.ChatMessageMapper;
import com.agentfoundry.persistence.mapper.ChatSessionMapper;
import com.agentfoundry.runtime.AgentEvent;
import com.agentfoundry.runtime.AgentEventListener;
import com.agentfoundry.session.ChatType;
import com.agentfoundry.session.InboundMessage;
import com.agentfoundry.session.SessionDispatcher;
import com.agentfoundry.session.SessionExecutionHandle;
import com.agentfoundry.session.SessionSourceType;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;
import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;

@Service
public class PlaygroundService {

    private static final Logger log = LoggerFactory.getLogger(PlaygroundService.class);

    private final SessionDispatcher sessionDispatcher;
    private final AgentMapper agentMapper;
    private final ChatSessionMapper sessionMapper;
    private final ChatMessageMapper messageMapper;
    private final AgentRunAdminService runAdminService;
    private final ObjectMapper objectMapper;

    public PlaygroundService(
            SessionDispatcher sessionDispatcher,
            AgentMapper agentMapper,
            ChatSessionMapper sessionMapper,
            ChatMessageMapper messageMapper,
            AgentRunAdminService runAdminService,
            ObjectMapper objectMapper
    ) {
        this.sessionDispatcher = sessionDispatcher;
        this.agentMapper = agentMapper;
        this.sessionMapper = sessionMapper;
        this.messageMapper = messageMapper;
        this.runAdminService = runAdminService;
        this.objectMapper = objectMapper;
    }

    public List<PlaygroundSessionView> listSessions(Long agentId, int limit) {
        int safeLimit = Math.min(50, Math.max(1, limit));
        return sessionMapper.findPlaygroundSessions(agentId, safeLimit).stream()
                .map(PlaygroundSessionView::from)
                .toList();
    }

    @Transactional
    public PlaygroundSessionView createSession(CreatePlaygroundSessionRequest req) {
        AgentEntity agent = agentMapper.findById(req.agentId());
        if (agent == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "Agent 不存在: id=" + req.agentId());
        }
        String sessionKey = generateSessionKey(req.agentId());
        ChatSessionEntity entity = new ChatSessionEntity();
        entity.setSessionKey(sessionKey);
        entity.setSourceType(SessionSourceType.PLAYGROUND.name());
        entity.setAgentId(req.agentId());
        entity.setChatType(ChatType.PLAYGROUND.name());
        entity.setTitle(req.title() != null && !req.title().isBlank() ? req.title().trim() : null);
        entity.setLastActiveAt(LocalDateTime.now(ZoneOffset.UTC));
        sessionMapper.insert(entity);
        return PlaygroundSessionView.from(entity);
    }

    public List<ChatMessageView> listMessages(String sessionKey) {
        ChatSessionEntity session = requirePlaygroundSession(sessionKey);
        return messageMapper.findBySessionId(session.getId()).stream()
                .map(runAdminService::toMessageView)
                .toList();
    }

    @Transactional
    public void clearMessages(String sessionKey) {
        ChatSessionEntity session = requirePlaygroundSession(sessionKey);
        messageMapper.deleteBySessionId(session.getId());
    }

    @Transactional
    public void deleteSession(String sessionKey) {
        ChatSessionEntity session = requirePlaygroundSession(sessionKey);
        messageMapper.deleteBySessionId(session.getId());
        sessionMapper.deleteById(session.getId());
    }

    public SseEmitter streamChat(PlaygroundChatRequest req) {
        String sessionKey = (req.sessionKey() != null && !req.sessionKey().isBlank())
                ? req.sessionKey().trim()
                : generateSessionKey(req.agentId());

        SseEmitter emitter = new SseEmitter(0L);
        CancellationToken token = new CancellationToken();
        AtomicBoolean completed = new AtomicBoolean(false);
        Object sendLock = new Object();

        Runnable onDisconnect = () -> {
            if (completed.compareAndSet(false, true)) {
                token.cancel();
            }
        };
        emitter.onCompletion(onDisconnect);
        emitter.onTimeout(onDisconnect);
        emitter.onError(ex -> onDisconnect.run());

        AgentEventListener listener = event -> {
            if (completed.get()) {
                return;
            }
            sendSse(emitter, sendLock, completed, token, event.eventType(), event);
            if (event instanceof AgentEvent.RunCompleted || event instanceof AgentEvent.RunFailed) {
                if (completed.compareAndSet(false, true)) {
                    synchronized (sendLock) {
                        try {
                            emitter.complete();
                        } catch (RuntimeException ignored) {
                            // Connection already closed by client
                        }
                    }
                }
            }
        };

        InboundMessage inbound = new InboundMessage(
                sessionKey,
                SessionSourceType.PLAYGROUND,
                ChatType.PLAYGROUND,
                null,
                req.agentId(),
                null,
                "playground-admin",
                "playground-admin",
                "管理员",
                req.message().trim(),
                null,
                null
        );

        SessionExecutionHandle handle = sessionDispatcher.dispatch(inbound, listener, token);
        sendSse(emitter, sendLock, completed, token, "session_info", Map.of(
                "runId", handle.runId(),
                "sessionId", handle.sessionId(),
                "sessionKey", handle.sessionKey()
        ));
        return emitter;
    }

    public PlaygroundCancelResponse cancelRun(long runId) {
        return new PlaygroundCancelResponse(sessionDispatcher.cancelRun(runId));
    }

    private void sendSse(
            SseEmitter emitter,
            Object sendLock,
            AtomicBoolean completed,
            CancellationToken token,
            String eventName,
            Object payload
    ) {
        if (completed.get()) {
            return;
        }
        synchronized (sendLock) {
            if (completed.get()) {
                return;
            }
            try {
                String json = objectMapper.writeValueAsString(payload);
                emitter.send(SseEmitter.event()
                        .name(eventName)
                        .data(json, MediaType.APPLICATION_JSON));
            } catch (IOException | IllegalStateException ex) {
                log.debug("Playground SSE client disconnected during {}: {}", eventName, ex.getMessage());
                if (completed.compareAndSet(false, true)) {
                    token.cancel();
                }
            }
        }
    }

    private ChatSessionEntity requirePlaygroundSession(String sessionKey) {
        if (sessionKey == null || sessionKey.isBlank()) {
            throw new BizException(ErrorCode.BAD_REQUEST, "sessionKey 不能为空");
        }
        ChatSessionEntity session = sessionMapper.findBySessionKey(sessionKey.trim());
        if (session == null || !SessionSourceType.PLAYGROUND.name().equals(session.getSourceType())) {
            throw new BizException(ErrorCode.NOT_FOUND, "Playground 会话不存在: " + sessionKey);
        }
        return session;
    }

    private static String generateSessionKey(Long agentId) {
        return "PLAYGROUND:" + agentId + ":" + UUID.randomUUID().toString().replace("-", "").substring(0, 16);
    }
}
