package com.agentfoundry.session;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.gateway.LlmMessage;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.mcp.McpToolRouter;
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
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

class SessionDispatcherTest {
    private final SessionSerialExecutor queue = new SessionSerialExecutor();
    private final AgentMapper agents = mock(AgentMapper.class);
    private final ChatSessionMapper sessions = mock(ChatSessionMapper.class);
    private final ChatMessageMapper messages = mock(ChatMessageMapper.class);
    private final AgentRunMapper runs = mock(AgentRunMapper.class);
    private final McpToolRouter tools = mock(McpToolRouter.class);
    private final AgentExecutor executor = mock(AgentExecutor.class);
    private final ChatSessionEntity session = new ChatSessionEntity();
    private SessionDispatcher dispatcher;

    @BeforeEach
    void setUp() {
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
        session.setOwnerUserId(7L);
        when(sessions.findPlaygroundSession(session.getSessionKey(), 7L)).thenReturn(session);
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
                1L, null, null, "7", "示例用户", "hello", null, null, 7L);
    }

    @Test
    void cancellationRejectsConflictsBetweenPersistedAndQueuedOwnership() throws Exception {
        var release = new CompletableFuture<Void>();
        queue.submit(session.getSessionKey(), release::join);
        var handle = dispatcher.dispatch(message(session.getSessionKey()), null, null);
        try {
            var conflicting = new AgentRunEntity();
            conflicting.setId(5L);
            conflicting.setSessionId(4L);
            conflicting.setAgentId(1L);
            conflicting.setOwnerUserId(8L);
            conflicting.setSessionSourceType("PLAYGROUND");
            when(runs.findVisibleById(5L, 8L)).thenReturn(conflicting);
            assertThatThrownBy(() -> dispatcher.cancelPlaygroundRun(5L, 8L)).isInstanceOf(BizException.class);
            assertThat(handle.cancellationToken().isCancelled()).isFalse();
        } finally {
            handle.cancellationToken().cancel();
            release.complete(null);
        }
        handle.completionFuture().get(3, TimeUnit.SECONDS);
        verifyNoInteractions(messages, tools);
        verify(executor, never()).execute(any(), any(), any());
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
        when(messages.findRecentBySessionId(4L, 20, 7L)).thenThrow(new IllegalStateException("offline"));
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
    void groupRebindingKeepsToolResultsAndMessagesWithTheOriginalAgent() throws Exception {
        AgentEntity other = new AgentEntity();
        other.setId(2L);
        other.setRuntimeType("NATIVE");
        other.setEnabled(true);
        other.setModelId(2L);
        when(agents.findById(2L)).thenReturn(other);
        var stored = new HashMap<String, ChatSessionEntity>();
        when(sessions.findBySessionKey(any())).thenAnswer(call -> stored.get(call.getArgument(0)));
        when(sessions.insert(any())).thenAnswer(call -> {
            ChatSessionEntity created = call.getArgument(0);
            created.setId(10L + stored.size());
            stored.put(created.getSessionKey(), created);
            return 1;
        });
        var histories = new HashMap<Long, List<ChatMessageEntity>>();
        when(messages.findRecentBySessionId(anyLong(), eq(20), eq(null))).thenAnswer(call ->
                histories.getOrDefault(call.getArgument(0), List.of()));
        when(messages.insert(any())).thenAnswer(call -> {
            ChatMessageEntity user = call.getArgument(0);
            histories.computeIfAbsent(user.getSessionId(), ignored -> new ArrayList<>()).add(user);
            return 1;
        });
        var contexts = new ArrayList<AgentExecutionContext>();
        when(executor.execute(any(), any(), any())).thenAnswer(call -> {
            AgentExecutionContext context = call.getArgument(0);
            contexts.add(context);
            return new AgentRunResult(context.runId(), AgentRunStatus.COMPLETED, "ok", 1, 0, 0, 0, null, 1);
        });

        var first = dispatchGroup(1L, "甲", "查询");
        var assistant = new ChatMessageEntity();
        assistant.setRole("ASSISTANT");
        assistant.setToolCallsJson(new ObjectMapper().writeValueAsString(List.of(new ToolCall("call1", "lookup", "{}"))));
        var tool = new ChatMessageEntity();
        tool.setRole("TOOL");
        tool.setToolCallId("call1");
        tool.setContent("仅 A 可见");
        histories.get(first.sessionId()).addAll(List.of(assistant, tool));
        var second = dispatchGroup(2L, "甲", "B 的消息");
        var back = dispatchGroup(1L, "乙", "继续");

        assertThat(second.sessionId()).isNotEqualTo(first.sessionId());
        assertThat(back.sessionId()).isEqualTo(first.sessionId());
        assertThat(contexts.getFirst().rawQuestion()).isEqualTo("查询");
        assertThat(contexts.getFirst().currentUserPrompt()).isEqualTo("[甲]: 查询");
        assertThat(contexts.get(1).historyMessages()).isEmpty();
        assertThat(contexts.get(2).historyMessages()).extracting(LlmMessage::content)
                .containsExactly("[甲]: 查询", null, "仅 A 可见");
    }

    private SessionExecutionHandle dispatchGroup(long agentId, String sender, String content) throws Exception {
        var inbound = new InboundMessage("7:" + agentId + ":GROUP:g", SessionSourceType.CHANNEL, ChatType.GROUP,
                7L, agentId, "g", null, sender, sender, content, null, null, null);
        var handle = dispatcher.dispatch(inbound, null, null);
        assertThat(handle.completionFuture().get(3, TimeUnit.SECONDS).status()).isEqualTo(AgentRunStatus.COMPLETED);
        return handle;
    }

    @ParameterizedTest
    @CsvSource({"7:DM:u, 1", "7:2:DM:u, 1", "7:1:DM:u, 2", "7:1:DM:other, 1", "8:1:DM:u, 1"})
    void rejectsLegacyChannelKeysAndMismatchedOwnersBeforeLoadingHistory(String key, long storedAgentId) {
        var inbound = new InboundMessage(key, SessionSourceType.CHANNEL, ChatType.DM,
                7L, 1L, "chat", "u", "u", null, "hello", null, null, null);
        var existing = new ChatSessionEntity();
        existing.setId(10L);
        existing.setSourceType("CHANNEL");
        existing.setChannelId(7L);
        existing.setSessionKey(key);
        existing.setAgentId(storedAgentId);
        when(sessions.findBySessionKey(key)).thenReturn(existing);
        assertThatThrownBy(() -> dispatcher.dispatch(inbound, null, null)).isInstanceOf(BizException.class);
        verifyNoInteractions(runs, messages);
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
