package com.agentfoundry.session;

import com.agentfoundry.agent.AgentDirectory;
import com.agentfoundry.agent.AgentRuntimeSpec;
import com.agentfoundry.common.concurrent.InMemoryKeyedSerialExecutor;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.gateway.LlmClient;
import com.agentfoundry.gateway.LlmClientRegistry;
import com.agentfoundry.gateway.LlmMessage;
import com.agentfoundry.gateway.LlmProtocol;
import com.agentfoundry.gateway.LlmRequest;
import com.agentfoundry.gateway.LlmResponse;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.knowledge.KnowledgeHit;
import com.agentfoundry.knowledge.KnowledgeRetrievalService;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.ResolvedChatModel;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.runtime.AgentEvent;
import com.agentfoundry.runtime.AgentEventListener;
import com.agentfoundry.runtime.AgentExecutionContext;
import com.agentfoundry.runtime.AgentExecutor;
import com.agentfoundry.runtime.AgentExecutorRegistry;
import com.agentfoundry.runtime.AgentRunResult;
import com.agentfoundry.runtime.AgentRunStatus;
import com.agentfoundry.runtime.AgentRuntimeType;
import com.agentfoundry.runtime.KnowledgeContext;
import com.agentfoundry.runtime.NativeAgentExecutor;
import com.agentfoundry.runtime.RunFailureCode;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.mockito.ArgumentCaptor;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.verifyNoMoreInteractions;
import static org.mockito.Mockito.when;

class SessionDispatcherTest {
    private final InMemoryKeyedSerialExecutor queue = new InMemoryKeyedSerialExecutor();
    private final AgentDirectory agents = mock(AgentDirectory.class);
    private final ChatSessionMapper sessions = mock(ChatSessionMapper.class);
    private final ChatMessageMapper messages = mock(ChatMessageMapper.class);
    private final AgentRunMapper runs = mock(AgentRunMapper.class);
    private final McpToolRouter tools = mock(McpToolRouter.class);
    private final AgentExecutor executor = mock(AgentExecutor.class);
    private final ChatSessionEntity session = new ChatSessionEntity();
    private AgentRuntimeSpec agentSpec;
    private final AtomicBoolean modelSupportsTools = new AtomicBoolean(true);
    private final LlmModelDirectory models = mock(LlmModelDirectory.class);
    private DefaultSessionDispatcher dispatcher;

    @BeforeEach
    void setUp() {
        modelSupportsTools.set(true);
        agentSpec = spec(1L, "请依据制度作答", List.of(), "AUTO", 5);
        when(agents.findRuntimeSpec(1L)).thenAnswer(call -> java.util.Optional.of(agentSpec));
        when(models.checkChatModelReady(eq(2L), any(Boolean.class))).thenAnswer(call -> {
            boolean requireTools = call.getArgument(1);
            if (requireTools && !modelSupportsTools.get()) {
                return "知识库工具检索需要支持工具调用的对话模型";
            }
            return null;
        });
        when(models.resolveEnabledChatModel(eq(2L), any(Boolean.class))).thenAnswer(call -> {
            boolean requireTools = call.getArgument(1);
            if (requireTools && !modelSupportsTools.get()) {
                throw new BizException(ErrorCode.CONFIGURATION_ERROR, "知识库工具检索需要支持工具调用的对话模型");
            }
            return new ResolvedChatModel(2L, 3L, LlmProtocol.OPENAI, "https://example.invalid", "sk", Map.of(),
                    "gpt", 65536, null, 30, modelSupportsTools.get(), true);
        });
        session.setId(4L);
        session.setSessionKey("PLAYGROUND:1:sample");
        session.setAgentId(1L);
        session.setSourceType("PLAYGROUND");
        session.setOwnerUserId(7L);
        when(sessions.findPlaygroundSession(session.getSessionKey(), 7L)).thenReturn(session);
        when(sessions.lockOwned(session.getSessionKey(), 7L)).thenReturn(4L);
        when(runs.insert(any())).thenAnswer(call -> {
            call.<AgentRunEntity>getArgument(0).setId(5L);
            return 1;
        });
        when(executor.runtimeType()).thenReturn(AgentRuntimeType.NATIVE);
        dispatcher = new DefaultSessionDispatcher(queue, new SessionContextLoader(messages, new ObjectMapper()),
                new AgentExecutorRegistry(List.of(executor)), tools, agents, models, sessions, messages, runs, new RunRegistration(sessions, runs));
    }

    private static AgentRuntimeSpec spec(long id, String prompt, List<Long> kbIds, String kbMode, int topK) {
        return new AgentRuntimeSpec(id, "Agent-" + id, "NATIVE", 2L, prompt, null, null,
                10, 180, 8000, 20, true, kbIds, kbMode, topK, 0.3, 6000, List.of(), false);
    }

    @AfterEach
    void tearDown() {
        queue.close();
    }

    private InboundMessage message(String key) {
        return new InboundMessage.PlaygroundInbound(key, 1L, 7L, "示例用户", "hello");
    }

    @ParameterizedTest
    @CsvSource({"PLAYGROUND, 住宿能报多少", "GROUP, '[甲]: 住宿能报多少'"})
    void playgroundAndFeishuGroupShareNativeKnowledgeToolLoop(ChatType type, String expectedPrompt) throws Exception {
        String question = "住宿能报多少";
        InboundMessage inbound = type == ChatType.GROUP
                ? new InboundMessage.ChannelInbound(7L, 1L, type, "g", "u", "甲", question, null)
                : new InboundMessage.PlaygroundInbound(session.getSessionKey(), 1L, 7L, "甲", question);
        when(sessions.insert(any())).thenAnswer(call -> {
            call.<ChatSessionEntity>getArgument(0).setId(6L);
            return 1;
        });
        agentSpec = spec(1L, "请依据制度作答", List.of(9L), "TOOL", 2);
        modelSupportsTools.set(true);
        var client = mock(LlmClient.class);
        when(client.protocol()).thenReturn(LlmProtocol.OPENAI);
        var search = new ToolCall("lookup", "knowledge_search", "{\"query\":\"差旅住宿标准\"}");
        when(client.streamChat(any(), any(), any())).thenReturn(
                new LlmResponse("", "", List.of(search), "tool_calls", null),
                new LlmResponse("每晚 500 元，见资料 1。", "", List.of(), "stop", null));
        var retrieval = mock(KnowledgeRetrievalService.class);
        when(retrieval.searchForAgent(eq(1L), eq(List.of(9L)), eq("差旅住宿标准"), eq(2), eq(0.3), any()))
                .thenReturn(List.of(new KnowledgeHit(9, "制度", 8, "差旅", 7, 0, "第三章", "每晚 500 元", 0.9)));
        var json = new ObjectMapper();
        var nativeExecutor = new NativeAgentExecutor(new LlmClientRegistry(List.of(client)), tools,
                json, new KnowledgeContext(retrieval, json));
        try {
            when(executor.execute(any(), any(), any())).thenAnswer(call -> nativeExecutor.execute(
                    call.getArgument(0), call.getArgument(1), call.getArgument(2)));
            var outcome = dispatcher.dispatch(inbound, null, null).completion().toCompletableFuture().get(5, TimeUnit.SECONDS);
            assertThat(outcome.succeeded()).isTrue();
            assertThat(outcome.statusCode()).isEqualTo("COMPLETED");
            assertThat(outcome.finalText()).contains("500 元", "资料 1");
            var context = ArgumentCaptor.forClass(AgentExecutionContext.class);
            verify(executor).execute(context.capture(), any(), any());
            assertThat(context.getValue().rawQuestion()).isEqualTo(question);
            assertThat(context.getValue().agent().usesKnowledgeTool()).isTrue();
            var requests = ArgumentCaptor.forClass(LlmRequest.class);
            verify(client, times(2)).streamChat(requests.capture(), any(), any());
            var first = requests.getAllValues().getFirst();
            assertThat(first.messages()).containsExactly(LlmMessage.user(expectedPrompt));
            assertThat(first.tools()).extracting(tool -> tool.name()).containsExactly("knowledge_search");
            var response = requests.getAllValues().getLast().messages().getLast();
            assertThat(response.toolCallId()).isEqualTo("lookup");
            assertThat(response.content()).contains("差旅", "第三章", "每晚 500 元");
            verify(retrieval).searchForAgent(eq(1L), eq(List.of(9L)), eq("差旅住宿标准"), eq(2), eq(0.3), any());
            verifyNoMoreInteractions(retrieval);
        } finally {
            nativeExecutor.destroy();
        }
    }

    @Test
    void knowledgeToolRequiresSupportedModelAtAdmissionAndDequeue() throws Exception {
        agentSpec = spec(1L, "请依据制度作答", List.of(9L), "TOOL", 5);
        modelSupportsTools.set(false);
        assertThatThrownBy(() -> dispatcher.dispatch(message(session.getSessionKey()), null, null))
                .isInstanceOf(BizException.class).hasMessageContaining("工具调用");
        verifyNoInteractions(runs);

        modelSupportsTools.set(true);
        var release = new CompletableFuture<Void>();
        queue.submit(session.getSessionKey(), release::join);
        List<AgentEvent> events = new ArrayList<>();
        var handle = dispatcher.dispatch(message(session.getSessionKey()), events::add, null);
        modelSupportsTools.set(false);
        release.complete(null);
        var outcome = handle.completion().toCompletableFuture().get(3, TimeUnit.SECONDS);
        assertThat(outcome.succeeded()).isFalse();
        assertThat(outcome.statusCode()).isEqualTo("FAILED");
        assertThat(outcome.errorMessage()).contains("工具调用");
        assertThat(events).containsExactly(
                new AgentEvent.RunFailed(5L, RunFailureCode.CONFIGURATION_ERROR, outcome.errorMessage()));
        verifyNoInteractions(messages, tools);
        verify(executor, never()).execute(any(), any(), any());
    }

    @Test
    void cancellationDequeuesImmediatelyAndReleasesCapacityBeforePreviousTaskFinishes() throws Exception {
        String key = session.getSessionKey();
        var started = new CompletableFuture<Void>();
        var release = new CompletableFuture<Void>();
        var drained = new CompletableFuture<Void>();
        assertThat(queue.submit(key, () -> {
            started.complete(null);
            release.join();
        })).isTrue();
        List<AgentEvent> events = new ArrayList<>();
        try {
            started.get(3, TimeUnit.SECONDS);
            var handle = dispatcher.dispatch(message(key), events::add, null);
            var visible = new AgentRunEntity();
            visible.setId(5L);
            visible.setSessionId(4L);
            visible.setAgentId(1L);
            visible.setOwnerUserId(7L);
            visible.setSessionSourceType("PLAYGROUND");
            when(runs.findVisibleById(5L, 7L, List.of())).thenReturn(visible);
            for (int i = 1; i < InMemoryKeyedSerialExecutor.DEFAULT_MAX_QUEUE_SIZE; i++) {
                assertThat(queue.submit(key, () -> {})).isTrue();
            }
            assertThat(queue.submit(key, () -> {})).isFalse();
            assertThat(dispatcher.cancelPlaygroundRun(5L, 7L)).isTrue();
            var outcome = handle.completion().toCompletableFuture().get(3, TimeUnit.SECONDS);
            assertThat(outcome).isEqualTo(DispatchOutcome.failed(5L, "FAILED", "运行已取消"));
            assertThat(release.isDone()).isFalse();
            assertThat(dispatcher.cancelPlaygroundRun(5L, 7L)).isFalse();
            assertThat(queue.submit(key, () -> drained.complete(null))).isTrue();
        } finally {
            release.complete(null);
        }
        drained.get(3, TimeUnit.SECONDS);
        assertThat(events).containsExactly(new AgentEvent.RunFailed(5L, RunFailureCode.CANCELLED, "运行已停止"));
        verify(runs).updateFinished(eq(5L), eq("FAILED"), eq(0), eq(0), eq(0), eq(0),
                eq("运行已取消"), any(), eq(0L));
        verifyNoInteractions(messages, tools);
        verify(executor, never()).execute(any(), any(), any());
    }

    @Test
    void cancellationRejectsConflictsBetweenPersistedAndQueuedOwnership() throws Exception {
        var release = new CompletableFuture<Void>();
        queue.submit(session.getSessionKey(), release::join);
        List<AgentEvent> events = new ArrayList<>();
        var handle = dispatcher.dispatch(message(session.getSessionKey()), events::add, null);
        try {
            var conflicting = new AgentRunEntity();
            conflicting.setId(5L);
            conflicting.setSessionId(4L);
            conflicting.setAgentId(1L);
            conflicting.setOwnerUserId(8L);
            conflicting.setSessionSourceType("PLAYGROUND");
            when(runs.findVisibleById(5L, 8L, List.of())).thenReturn(conflicting);
            assertThatThrownBy(() -> dispatcher.cancelPlaygroundRun(5L, 8L)).isInstanceOf(BizException.class);
        } finally {
            handle.cancel();
            release.complete(null);
        }
        var outcome = handle.completion().toCompletableFuture().get(3, TimeUnit.SECONDS);
        assertThat(outcome.succeeded()).isFalse();
        assertThat(events).containsExactly(new AgentEvent.RunFailed(5L, RunFailureCode.CANCELLED, "运行已停止"));
        verifyNoInteractions(messages, tools);
        verify(executor, never()).execute(any(), any(), any());
    }

    @Test
    void unexpectedSetupFailureFinishesRunAndClosesStreamWithoutExposingDetails() throws Exception {
        when(tools.buildRegistry(any())).thenThrow(new IllegalStateException("internal detail"));
        List<AgentEvent> events = new ArrayList<>();
        var handle = dispatcher.dispatch(message(session.getSessionKey()), events::add, null);
        var outcome = handle.completion().toCompletableFuture().get(3, TimeUnit.SECONDS);
        assertThat(outcome.succeeded()).isFalse();
        assertThat(outcome.errorMessage()).doesNotContain("internal detail");
        assertThat(events).hasSize(2);
        assertThat(events.getFirst()).isInstanceOfSatisfying(AgentEvent.RunStarted.class, started -> {
            assertThat(started.runId()).isEqualTo(5L);
            assertThat(started.sessionId()).isEqualTo(4L);
            assertThat(started.queueMs()).isNotNegative();
        });
        assertThat(events.getLast()).isEqualTo(
                new AgentEvent.RunFailed(5L, RunFailureCode.INTERNAL_ERROR, outcome.errorMessage()));
        verify(runs).updateFinished(eq(5L), eq("FAILED"), eq(0), eq(0), eq(0), eq(0),
                eq(outcome.errorMessage()), any(), anyLong());
    }

    @Test
    void stillNotifiesClientIfHistoryAndFailurePersistenceAreUnavailable() throws Exception {
        when(messages.findRecentBySessionId(4L, 20, 7L)).thenThrow(new IllegalStateException("offline"));
        when(runs.updateFinished(eq(5L), eq("FAILED"), eq(0), eq(0), eq(0), eq(0), any(), any(), anyLong()))
                .thenThrow(new IllegalStateException("offline"));
        List<AgentEvent> events = new ArrayList<>();
        var handle = dispatcher.dispatch(message(session.getSessionKey()), events::add, null);
        var outcome = handle.completion().toCompletableFuture().get(3, TimeUnit.SECONDS);
        assertThat(outcome.succeeded()).isFalse();
        assertThat(events).containsExactly(
                new AgentEvent.RunFailed(5L, RunFailureCode.INTERNAL_ERROR, outcome.errorMessage()));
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
        assertThat(handle.completion().toCompletableFuture().get(3, TimeUnit.SECONDS).succeeded()).isTrue();
        assertThat(events).containsExactly(new AgentEvent.RunStarted(5L, 4L), completed);
    }

    @Test
    void groupRebindingKeepsToolResultsAndMessagesWithTheOriginalAgent() throws Exception {
        AgentRuntimeSpec other = spec(2L, "sys", List.of(), "AUTO", 5);
        when(agents.findRuntimeSpec(2L)).thenReturn(java.util.Optional.of(other));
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

        assertThat(first.sessionKey()).isEqualTo("7:1:GROUP:g");
        assertThat(second.sessionKey()).isEqualTo("7:2:GROUP:g");
        assertThat(second.sessionId()).isNotEqualTo(first.sessionId());
        assertThat(back.sessionId()).isEqualTo(first.sessionId());
        assertThat(contexts.getFirst().rawQuestion()).isEqualTo("查询");
        assertThat(contexts.getFirst().currentUserPrompt()).isEqualTo("[甲]: 查询");
        assertThat(contexts.get(1).historyMessages()).isEmpty();
        assertThat(contexts.get(2).historyMessages()).extracting(LlmMessage::content)
                .containsExactly("[甲]: 查询", null, "仅 A 可见");
    }

    private DispatchHandle dispatchGroup(long agentId, String sender, String content) throws Exception {
        InboundMessage inbound = new InboundMessage.ChannelInbound(
                7L, agentId, ChatType.GROUP, "g", sender, sender, content, null);
        var handle = dispatcher.dispatch(inbound, null, null);
        assertThat(handle.completion().toCompletableFuture().get(3, TimeUnit.SECONDS).succeeded()).isTrue();
        return handle;
    }

    @ParameterizedTest
    @CsvSource({"2, 7, CHANNEL", "1, 8, CHANNEL", "1, 7, PLAYGROUND"})
    void rejectsMismatchedStoredChannelSessionOwnersBeforeLoadingHistory(
            long storedAgentId, long storedChannelId, String storedSourceType) {
        InboundMessage inbound = new InboundMessage.ChannelInbound(
                7L, 1L, ChatType.DM, "chat", "u", null, "hello", null);
        var existing = new ChatSessionEntity();
        existing.setId(10L);
        existing.setSourceType(storedSourceType);
        existing.setChannelId(storedChannelId);
        existing.setSessionKey("7:1:DM:u");
        existing.setAgentId(storedAgentId);
        when(sessions.findBySessionKey("7:1:DM:u")).thenReturn(existing);
        assertThatThrownBy(() -> dispatcher.dispatch(inbound, null, null)).isInstanceOf(BizException.class);
        verifyNoInteractions(runs, messages);
    }

    @Test
    void rejectsInvalidChannelChatTypeBeforeLoadingHistory() {
        InboundMessage inbound = new InboundMessage.ChannelInbound(
                7L, 1L, ChatType.PLAYGROUND, "chat", "u", null, "hello", null);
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
