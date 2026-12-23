package com.agentfoundry.session;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.persistence.entity.AgentEntity;
import com.agentfoundry.persistence.entity.AgentRunEntity;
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
import com.agentfoundry.runtime.AgentExecutor;
import com.agentfoundry.runtime.AgentExecutorRegistry;
import com.agentfoundry.runtime.AgentRunResult;
import com.agentfoundry.runtime.AgentRunStatus;
import com.agentfoundry.runtime.AgentRuntimeType;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

class SessionDispatcherTest {
    private final SessionSerialExecutor queue = new SessionSerialExecutor();
    private final ChatSessionMapper sessions = mock(ChatSessionMapper.class);
    private final ChatMessageMapper messages = mock(ChatMessageMapper.class);
    private final AgentRunMapper runs = mock(AgentRunMapper.class);
    private final McpToolRouter tools = mock(McpToolRouter.class);
    private final AgentExecutor executor = mock(AgentExecutor.class);
    private final ChatSessionEntity session = new ChatSessionEntity();
    private SessionDispatcher dispatcher;

    @BeforeEach
    void setUp() {
        AgentMapper agents = mock(AgentMapper.class);
        LlmModelMapper models = mock(LlmModelMapper.class);
        LlmProviderMapper providers = mock(LlmProviderMapper.class);
        AgentEntity agent = new AgentEntity();
        agent.setId(1L);
        agent.setRuntimeType("NATIVE");
        agent.setEnabled(true);
        agent.setModelId(2L);
        LlmModelEntity model = new LlmModelEntity();
        model.setId(2L);
        model.setEnabled(true);
        model.setProviderId(3L);
        LlmProviderEntity provider = new LlmProviderEntity();
        provider.setEnabled(true);
        when(agents.findById(1L)).thenReturn(agent);
        when(models.findById(2L)).thenReturn(model);
        when(providers.findById(3L)).thenReturn(provider);
        session.setId(4L);
        session.setSessionKey("PLAYGROUND:1:sample");
        session.setAgentId(1L);
        session.setSourceType("PLAYGROUND");
        when(sessions.findBySessionKey(session.getSessionKey())).thenReturn(session);
        when(runs.insert(any())).thenAnswer(call -> {
            call.<AgentRunEntity>getArgument(0).setId(5L);
            return 1;
        });
        when(executor.runtimeType()).thenReturn(AgentRuntimeType.NATIVE);
        dispatcher = new SessionDispatcher(queue, new SessionContextLoader(messages, new ObjectMapper()),
                new AgentExecutorRegistry(List.of(executor)), tools, agents, models, providers, sessions, messages, runs);
    }

    @AfterEach
    void tearDown() {
        queue.destroy();
    }

    private InboundMessage message(String key) {
        return new InboundMessage(key, SessionSourceType.PLAYGROUND, ChatType.PLAYGROUND, null,
                1L, null, null, null, null, "hello", null, null);
    }

    @Test
    void unexpectedSetupFailureFinishesRunAndClosesStreamWithoutExposingDetails() throws Exception {
        when(tools.buildRegistryForAgent(1L)).thenThrow(new IllegalStateException("internal detail"));
        List<AgentEvent> events = new ArrayList<>();
        var handle = dispatcher.dispatch(message(session.getSessionKey()), events::add, null);
        var result = handle.completionFuture().get(3, TimeUnit.SECONDS);
        assertThat(result.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(result.errorMessage()).doesNotContain("internal detail");
        assertThat(events).containsExactly(new AgentEvent.RunStarted(5L, 4L),
                new AgentEvent.RunFailed(5L, "INTERNAL_ERROR", result.errorMessage()));
        verify(runs).updateFinished(eq(5L), eq("FAILED"), eq(0), eq(0), eq(0), eq(0),
                eq(result.errorMessage()), any(), anyLong());
    }

    @Test
    void stillNotifiesClientIfHistoryAndFailurePersistenceAreUnavailable() throws Exception {
        when(messages.findRecentBySessionId(4L, 20)).thenThrow(new IllegalStateException("offline"));
        when(runs.updateFinished(eq(5L), eq("FAILED"), eq(0), eq(0), eq(0), eq(0), any(), any(), anyLong()))
                .thenThrow(new IllegalStateException("offline"));
        List<AgentEvent> events = new ArrayList<>();
        var handle = dispatcher.dispatch(message(session.getSessionKey()), events::add, null);
        var result = handle.completionFuture().get(3, TimeUnit.SECONDS);
        assertThat(result.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(events).containsExactly(new AgentEvent.RunFailed(5L, "INTERNAL_ERROR", result.errorMessage()));
    }

    @Test
    void activityRefreshFailureDoesNotReplaceCompletedRunOrSendAnotherTerminalEvent() throws Exception {
        when(sessions.touchLastActive(eq(4L), any())).thenReturn(1).thenThrow(new IllegalStateException("offline"));
        AgentEvent.RunCompleted completed = new AgentEvent.RunCompleted(5L, "done", 1, 4, 1);
        when(executor.execute(any(), any(), any())).thenAnswer(call -> {
            call.<AgentEventListener>getArgument(1).onEvent(completed);
            return new AgentRunResult(5L, AgentRunStatus.COMPLETED, "done", 1, 0, 4, 1, null, 20L);
        });
        List<AgentEvent> events = new ArrayList<>();
        var handle = dispatcher.dispatch(message(session.getSessionKey()), events::add, null);
        assertThat(handle.completionFuture().get(3, TimeUnit.SECONDS).status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(events).containsExactly(new AgentEvent.RunStarted(5L, 4L), completed);
    }

    @Test
    void rejectsForeignPlaygroundKeysAndMismatchedStoredOwnersBeforeCreatingRun() {
        assertThatThrownBy(() -> dispatcher.dispatch(message("PLAYGROUND:10:sample"), null, null))
                .isInstanceOf(BizException.class);
        session.setAgentId(10L);
        assertThatThrownBy(() -> dispatcher.dispatch(message(session.getSessionKey()), null, null))
                .isInstanceOf(BizException.class);
        session.setAgentId(1L);
        session.setSourceType("CHANNEL");
        assertThatThrownBy(() -> dispatcher.dispatch(message(session.getSessionKey()), null, null))
                .isInstanceOf(BizException.class);
        verifyNoInteractions(runs, messages);
    }
}
