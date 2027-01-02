package com.agentfoundry.session;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import com.agentfoundry.agent.AgentDirectory;
import com.agentfoundry.agent.AgentRuntimeSpec;
import com.agentfoundry.assembly.AgentRunner;
import com.agentfoundry.assembly.RunContextBuilder;
import com.agentfoundry.assembly.RunInput;
import com.agentfoundry.auth.CurrentUser;
import com.agentfoundry.common.concurrent.InMemoryKeyedSerialExecutor;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.knowledge.KnowledgeHit;
import com.agentfoundry.knowledge.KnowledgeRetrievalService;
import com.agentfoundry.llm.ChatModelFactory;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.mcp.McpBindingSpec;
import com.agentfoundry.mcp.McpServerConfig;
import com.agentfoundry.mcp.McpToolDescriptor;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.McpTransportType;
import com.agentfoundry.mcp.ToolExecutionResult;
import com.agentfoundry.mcp.ToolRegistry;
import com.agentfoundry.playground.PlaygroundController;
import com.agentfoundry.playground.PlaygroundService;
import com.agentfoundry.runtime.api.AgentEvent;
import com.agentfoundry.runtime.api.AgentEventListener;
import com.agentfoundry.runtime.api.AgentRunResult;
import com.agentfoundry.runtime.api.AgentRunStatus;
import com.agentfoundry.runtime.api.ChatModel;
import com.agentfoundry.runtime.api.ChatRequest;
import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.LlmResponse;
import com.agentfoundry.runtime.api.LlmStreamHandler;
import com.agentfoundry.runtime.api.ModelException;
import com.agentfoundry.runtime.api.RunFailureCode;
import com.agentfoundry.runtime.api.TokenUsage;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.skill.SkillDirectory;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.mockito.ArgumentCaptor;
import org.slf4j.LoggerFactory;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.web.method.annotation.AuthenticationPrincipalArgumentResolver;
import tools.jackson.databind.ObjectMapper;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.spy;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.verifyNoMoreInteractions;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.asyncDispatch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.setup.MockMvcBuilders.standaloneSetup;

class SessionDispatcherTest {
    private final InMemoryKeyedSerialExecutor queue = new InMemoryKeyedSerialExecutor();
    private final AgentDirectory agents = mock(AgentDirectory.class);
    private final ChatSessionMapper sessions = mock(ChatSessionMapper.class);
    private final ChatMessageMapper messages = mock(ChatMessageMapper.class);
    private final AgentRunMapper runs = mock(AgentRunMapper.class);
    private final McpToolRouter tools = mock(McpToolRouter.class);
    private final AgentRunner.Execution executor = mock(AgentRunner.Execution.class);
    private final ChatModel client = mock(ChatModel.class);
    private final KnowledgeRetrievalService retrieval = mock(KnowledgeRetrievalService.class);
    private final SkillDirectory skills = mock(SkillDirectory.class);
    private AgentRunner runner;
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
        var factory = mock(ChatModelFactory.class);
        when(factory.bind(eq(2L), any(Boolean.class), any(Boolean.class), any(Boolean.class))).thenAnswer(call -> {
            boolean requireTools = call.getArgument(1);
            if (requireTools && !modelSupportsTools.get()) {
                throw new BizException(ErrorCode.CONFIGURATION_ERROR, "知识库工具检索需要支持工具调用的对话模型");
            }
            return new ChatModelFactory.BoundModel(2L, 65536, null, modelSupportsTools.get(), client);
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
        var json = new ObjectMapper();
        when(tools.resolveTools(any(), any(), anyBoolean()))
                .thenReturn(new McpToolRouter.Resolution(ToolRegistry.empty(), Map.of()));
        runner = spy(new AgentRunner(agents, models, factory,
                new RunContextBuilder(tools, retrieval, json, skills)));
        dispatcher = new DefaultSessionDispatcher(queue, new SessionContextLoader(messages, json),
                runner, json, sessions, messages, runs, new RunRegistration(sessions, runs));
    }

    @ParameterizedTest
    @CsvSource({"empty,false,false", "prefix,true,false", "failure,false,true"})
    void playgroundMetrics(String sample, boolean history, boolean fail) throws Exception {
        var skill = new SkillDirectory.Summary(3, "guide", "PRIVATE-catalog", true, 1, 1);
        agentSpec = new AgentRuntimeSpec(1, "sample", "NATIVE", 2L, "PRIVATE-system", null, null,
                3, 30, 8000, 20, true, List.of(), "AUTO", 5, 0.3, 6000,
                List.of(new McpBindingSpec(1L, null)), true, List.of(skill));
        when(skills.load(1L, skill)).thenReturn(new SkillDirectory.Instructions("PRIVATE-guide".repeat(30), List.of("ref")));
        when(skills.read(1L, skill, "ref")).thenReturn("PRIVATE-reference".repeat(500));
        if (history) when(messages.findRecentTurns(4L, 20, 7L)).thenReturn(List.of(
                new ChatMessageMapper.HistoryRow(1L, "USER", null, "PRIVATE-old", null, null, null, false),
                new ChatMessageMapper.HistoryRow(1L, "ASSISTANT", null, "PRIVATE-reply", null, null, null, false)));
        var server = new McpServerConfig(1, "example", McpTransportType.SSE, "https://invalid.test",
                Map.of("test", "PRIVATE-key"), "", 3);
        var registry = ToolRegistry.builder().registerServerTools(server,
                List.of(new McpToolDescriptor("lookup", "PRIVATE-description", null, true)), null).build();
        when(tools.resolveTools(any(), any(), anyBoolean())).thenReturn(new McpToolRouter.Resolution(registry, Map.of()));
        var count = new AtomicInteger();
        when(client.streamChat(any(), any(), any())).thenAnswer(invocation -> {
            int n = count.incrementAndGet();
            invocation.<LlmStreamHandler>getArgument(1).onAdmitted(1000, n == 1);
            return switch (n) {
                case 1 -> throw new ModelException(ModelException.Kind.RETRY_WITH_DEFAULTS, "PRIVATE-error");
                case 2 -> new LlmResponse("", "PRIVATE-reason", List.of(
                        new ToolCall("PRIVATE-file", "read_skill_resource", "{\"skill\":\"guide\",\"path\":\"ref\"}"),
                        new ToolCall("PRIVATE-a", "mcp_1__lookup", "{\"q\":1}"),
                        new ToolCall("PRIVATE-b", "mcp_1__lookup", "{\"q\":2}")), "tool_calls",
                        new TokenUsage(100, 9, 20), true, new LlmResponse.ReportedUsage(100, 9, 20, null));
                case 3 -> new LlmResponse("", "", List.of(new ToolCall("PRIVATE-c", "mcp_1__lookup", "{}"),
                        new ToolCall("PRIVATE-d", "mcp_1__lookup", "{}"),
                        new ToolCall("PRIVATE-e", "mcp_1__lookup", "{}")), "tool_calls", null);
                case 4 -> throw new ModelException(ModelException.Kind.UNSUPPORTED_TOOL_CHOICE, "PRIVATE-reject");
                case 5 -> new LlmResponse("PRIVATE-answer", "", fail
                        ? List.of(new ToolCall("PRIVATE-x", "mcp_1__lookup", "{}")) : List.of(),
                        fail ? "tool_calls" : "stop", new TokenUsage(300, 11));
                default -> throw new AssertionError("unexpected model request");
            };
        });
        var secondDone = new CountDownLatch(1);
        when(tools.execute(any(), any(), any(Integer.class), any())).thenAnswer(invocation -> {
            String id = invocation.<ToolCall>getArgument(1).id();
            if (id.equals("PRIVATE-a")) {
                assertThat(secondDone.await(3, TimeUnit.SECONDS)).isTrue();
            }
            return new ToolExecutionResult(false, "PRIVATE-result", 2, "PRIVATE-name", false, true);
        });

        var logger = (Logger) LoggerFactory.getLogger("run.metrics");
        var saved = logger.getLevel();
        var done = new CountDownLatch(1);
        var capture = new ListAppender<ILoggingEvent>() {
            @Override protected void append(ILoggingEvent event) {
                super.append(event);
                String line = event.getFormattedMessage();
                if (line.contains("\"kind\":\"tool\"") && line.contains("\"index\":2")) secondDone.countDown();
                if (line.contains("\"kind\":\"dispatch\"")) done.countDown();
            }
        };
        capture.start();
        logger.addAppender(capture);
        logger.setLevel(Level.DEBUG);
        try {
            var service = new PlaygroundService(dispatcher, dispatcher, mock(PlaygroundSessionStore.class), new ObjectMapper());
            var mvc = standaloneSetup(new PlaygroundController(service))
                    .setCustomArgumentResolvers(new AuthenticationPrincipalArgumentResolver()).build();
            var principal = new CurrentUser(7, "test", "sample", "USER", false);
            SecurityContextHolder.getContext().setAuthentication(new UsernamePasswordAuthenticationToken(principal, null));
            var async = mvc.perform(post("/api/playground/chat/stream").contentType("application/json")
                    .content("""
                            {"agentId":1,"sessionKey":"PLAYGROUND:1:sample","message":"/guide PRIVATE-question"}
                            """)).andReturn();
            async.getAsyncResult(5000);
            var response = mvc.perform(asyncDispatch(async)).andReturn().getResponse();
            assertThat(done.await(5, TimeUnit.SECONDS)).isTrue();
            assertThat(response.getStatus()).isEqualTo(200);
            String sse = response.getContentAsString();
            assertThat(sse).contains("event:session_info", "event:run_started", "event:tool_call_finished",
                    fail ? "event:run_failed" : "event:run_completed").doesNotContain("RUN_METRIC");
            assertThat(sse.split("event:step_finished", -1)).hasSize(fail ? 3 : 4);
            if (!fail) assertThat(sse).contains("\"promptTokens\":400", "\"completionTokens\":20", "\"cachedPromptTokens\":20");
            verify(runs).updateFinished(eq(5L), eq(fail ? "MAX_STEPS_EXCEEDED" : "COMPLETED"), eq(3),
                    eq(6), eq(400), eq(20), any(), any(), any());
        } finally {
            SecurityContextHolder.clearContext();
            logger.setLevel(saved);
            logger.detachAppender(capture);
            capture.stop();
        }

        var json = new ObjectMapper();
        var lines = capture.list.stream().map(e -> e.getFormattedMessage().substring("RUN_METRIC ".length())).toList();
        assertThat(String.join("", lines)).doesNotContain("PRIVATE", "lookup", "guide", "call_", "reasoning");
        var rows = lines.stream().map(json::readTree).toList();
        var attempts = rows.stream().filter(row -> row.path("kind").asString().equals("attempt")).toList();
        assertThat(attempts).extracting(row -> row.path("outcome").asString())
                .containsExactly("RETRY_WITH_DEFAULTS", "RETURNED", "RETURNED", "UNSUPPORTED_TOOL_CHOICE", "RETURNED");
        assertThat(attempts.get(0).path("lowEffort").asBoolean()).isTrue();
        assertThat(attempts.get(1).path("lowEffort").asBoolean()).isFalse();
        assertThat(attempts.get(0).path("estimate").has("history")).isEqualTo(history);
        assertThat(attempts.get(0).path("estimate").path("catalog").asInt()).isPositive();
        assertThat(attempts.get(1).path("reported").path("cacheRead").asInt()).isEqualTo(20);
        assertThat(attempts.get(2).path("reported").isNull()).isTrue();
        assertThat(attempts.get(2).path("estimate").path("result2").asInt()).isPositive();
        assertThat(attempts.get(3).path("choice").asString()).isEqualTo("NONE");
        assertThat(attempts.get(4).path("tools").asInt()).isZero();
        var calls = rows.stream().filter(row -> row.path("kind").asString().equals("tool")).toList();
        assertThat(calls).hasSize(7);
        assertThat(calls.stream().filter(row -> row.path("invoked").asBoolean())).hasSize(6);
        assertThat(calls.getFirst().path("modelChars").asInt()).isGreaterThan(calls.getFirst().path("historyChars").asInt());
        assertThat(calls.get(1).path("truncated").asBoolean()).isTrue();
        assertThat(calls.get(2).path("index").asInt()).isEqualTo(2);
        assertThat(calls.get(3).path("index").asInt()).isEqualTo(1);
        assertThat(calls.stream().filter(row -> row.path("blocked").asBoolean())).hasSize(1);
        assertThat(rows.stream().filter(row -> row.path("kind").asString().equals("step"))).hasSize(fail ? 2 : 3);
        assertThat(rows.stream().filter(row -> row.path("kind").asString().equals("unfinished"))).hasSize(fail ? 1 : 0);
        Files.write(Path.of("target", "metrics-" + sample + ".jsonl"), lines);
    }

    private void stubExecution() {
        doAnswer(call -> {
            AgentRunner.PreparedRun run = (AgentRunner.PreparedRun) call.callRealMethod();
            return new AgentRunner.PreparedRun(run.modelId(), run.historyWindowSize(), executor);
        }).when(runner).prepare(anyLong());
    }

    private static AgentRuntimeSpec spec(long id, String prompt, List<Long> kbIds, String kbMode, int topK) {
        return new AgentRuntimeSpec(id, "Agent-" + id, "NATIVE", 2L, prompt, null, null,
                10, 180, 8000, 20, true, kbIds, kbMode, topK, 0.3, 6000,
                kbIds.isEmpty() ? List.of(new McpBindingSpec(1L, null)) : List.of(), false, List.of());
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
        var search = new ToolCall("lookup", "knowledge_search", "{\"query\":\"差旅住宿标准\"}");
        when(client.streamChat(any(), any(), any())).thenReturn(
                new LlmResponse("", "", List.of(search), "tool_calls", null),
                new LlmResponse("每晚 500 元，见资料 1。", "", List.of(), "stop", null));
        when(retrieval.searchForAgent(eq(1L), eq(List.of(9L)), eq("差旅住宿标准"), eq(2), eq(0.3), any()))
                .thenReturn(List.of(new KnowledgeHit(9, "制度", 8, "差旅", 7, 0, "第三章", "每晚 500 元", 0.9)));
        var outcome = dispatcher.dispatch(inbound, null, null).completion().toCompletableFuture().get(5, TimeUnit.SECONDS);
        assertThat(outcome.succeeded()).isTrue();
        assertThat(outcome.statusCode()).isEqualTo("COMPLETED");
        assertThat(outcome.finalText()).contains("500 元", "资料 1");
        verify(agents, times(2)).findRuntimeSpec(1L);
        verify(runs, times(2)).updateKnowledge(eq(5L), any());
        var requests = ArgumentCaptor.forClass(ChatRequest.class);
        verify(client, times(2)).streamChat(requests.capture(), any(), any());
        var first = requests.getAllValues().getFirst();
        assertThat(first.messages()).containsExactly(LlmMessage.user(expectedPrompt));
        assertThat(first.tools()).extracting(tool -> tool.name()).containsExactly("knowledge_search");
        var response = requests.getAllValues().getLast().messages().getLast();
        assertThat(response.toolCallId()).isEqualTo("lookup");
        assertThat(response.content()).contains("差旅", "第三章", "每晚 500 元");
        verify(retrieval).searchForAgent(eq(1L), eq(List.of(9L)), eq("差旅住宿标准"), eq(2), eq(0.3), any());
        verifyNoMoreInteractions(retrieval);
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
                new AgentEvent.RunFailed(5L, ErrorCode.CONFIGURATION_ERROR.name(), outcome.errorMessage()));
        verifyNoInteractions(messages, tools);
        verify(client, never()).streamChat(any(), any(), any());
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
        verify(client, never()).streamChat(any(), any(), any());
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
        verify(client, never()).streamChat(any(), any(), any());
    }

    @Test
    void unexpectedSetupFailureFinishesRunAndClosesStreamWithoutExposingDetails() throws Exception {
        when(tools.resolveTools(any(), any(), eq(true))).thenThrow(new IllegalStateException("internal detail"));
        List<AgentEvent> events = new ArrayList<>();
        var handle = dispatcher.dispatch(message(session.getSessionKey()), events::add, null);
        var outcome = handle.completion().toCompletableFuture().get(3, TimeUnit.SECONDS);
        assertThat(outcome.succeeded()).isFalse();
        assertThat(outcome.errorMessage()).doesNotContain("internal detail");
        assertThat(events).hasSize(2);
        assertThat(events.getFirst()).isInstanceOfSatisfying(RunStarted.class, started -> {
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
        when(messages.findRecentTurns(4L, 20, 7L)).thenThrow(new IllegalStateException("offline"));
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
        stubExecution();
        when(executor.execute(any(), any(), any())).thenAnswer(call -> {
            call.<AgentEventListener>getArgument(1).onEvent(completed);
            return new AgentRunResult(5L, AgentRunStatus.COMPLETED, "done", 1, 0, 4, 1, null, 20L);
        });
        List<AgentEvent> events = new ArrayList<>();
        var handle = dispatcher.dispatch(message(session.getSessionKey()), events::add, null);
        assertThat(handle.completion().toCompletableFuture().get(3, TimeUnit.SECONDS).succeeded()).isTrue();
        assertThat(events).containsExactly(new RunStarted(5L, 4L), completed);
    }

    @Test
    void groupRebindingRestoresOnlyTheOriginalAgentsDialogue() throws Exception {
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
        var histories = new HashMap<Long, List<ChatMessageMapper.HistoryRow>>();
        when(messages.findRecentTurns(anyLong(), eq(20), eq(null))).thenAnswer(call ->
                histories.getOrDefault(call.getArgument(0), List.of()));
        var contexts = new ArrayList<RunInput>();
        stubExecution();
        when(executor.execute(any(), any(), any())).thenAnswer(call -> {
            RunInput context = call.getArgument(0);
            contexts.add(context);
            return new AgentRunResult(context.runId(), AgentRunStatus.COMPLETED, "ok", 1, 0, 0, 0, null, 1);
        });

        var first = dispatchGroup(1L, "甲", "查询");
        histories.put(first.sessionId(), List.of(new ChatMessageMapper.HistoryRow(5L, "USER", "甲", "查询", null, null, null, false),
                new ChatMessageMapper.HistoryRow(5L, "ASSISTANT", null, "已发货", null, null, null, false)));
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
                .containsExactly("[甲]: 查询", "已发货");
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
