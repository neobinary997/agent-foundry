package com.agentfoundry.playground;

import com.agentfoundry.auth.CurrentUser;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.AgentEvent;
import com.agentfoundry.runtime.api.AgentEventListener;
import com.agentfoundry.session.PlaygroundHistory;
import com.agentfoundry.session.DispatchHandle;
import com.agentfoundry.session.InboundMessage;
import com.agentfoundry.session.MessageDispatcher;
import com.agentfoundry.session.PlaygroundRunCanceller;
import com.agentfoundry.session.PlaygroundSessionStore;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Service;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;
import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

@Service
public class PlaygroundService {

    private static final Logger log = LoggerFactory.getLogger(PlaygroundService.class);

    private final MessageDispatcher messageDispatcher;
    private final PlaygroundRunCanceller runCanceller;
    private final PlaygroundSessionStore sessionStore;
    private final ObjectMapper objectMapper;

    public PlaygroundService(
            MessageDispatcher messageDispatcher,
            PlaygroundRunCanceller runCanceller,
            PlaygroundSessionStore sessionStore,
            ObjectMapper objectMapper
    ) {
        this.messageDispatcher = messageDispatcher;
        this.runCanceller = runCanceller;
        this.sessionStore = sessionStore;
        this.objectMapper = objectMapper;
    }

    public List<PlaygroundSessionView> listSessions(CurrentUser user, Long agentId, int limit) {
        return sessionStore.listSessions(user.id(), agentId, limit).stream()
                .map(PlaygroundSessionView::from)
                .toList();
    }

    public PlaygroundSessionView createSession(CurrentUser user, CreatePlaygroundSessionRequest req) {
        return PlaygroundSessionView.from(sessionStore.createSession(user.id(), req.agentId(), req.title()));
    }

    public PlaygroundHistory history(CurrentUser user, String sessionKey, int limit, Long beforeId, Long afterId) {
        return sessionStore.history(user.id(), sessionKey, limit, beforeId, afterId);
    }

    public void clearMessages(CurrentUser user, String sessionKey) {
        sessionStore.clearMessages(user.id(), sessionKey);
    }

    public void deleteSession(CurrentUser user, String sessionKey) {
        sessionStore.deleteSession(user.id(), sessionKey);
    }

    public SseEmitter streamChat(CurrentUser user, PlaygroundChatRequest req) {
        String sessionKey = req.sessionKey() == null ? null : req.sessionKey().trim();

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

        InboundMessage inbound = new InboundMessage.PlaygroundInbound(
                sessionKey,
                req.agentId(),
                user.id(),
                user.displayName(),
                req.message().trim()
        );

        // The queue may start a task before dispatch returns. Publish the server-assigned key first.
        synchronized (sendLock) {
            DispatchHandle handle = messageDispatcher.dispatch(inbound, listener, token);
            sendSse(emitter, sendLock, completed, token, "session_info", Map.of(
                    "runId", handle.runId(),
                    "sessionId", handle.sessionId(),
                    "sessionKey", handle.sessionKey()
            ));
        }
        return emitter;
    }

    public PlaygroundCancelResponse cancelRun(CurrentUser user, long runId) {
        return new PlaygroundCancelResponse(runCanceller.cancelPlaygroundRun(runId, user.id()));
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
}
