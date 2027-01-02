package com.agentfoundry.assembly;

import com.agentfoundry.agent.AgentDirectory;
import com.agentfoundry.agent.AgentRuntimeSpec;
import com.agentfoundry.knowledge.KnowledgeHit;
import com.agentfoundry.knowledge.KnowledgeRetrievalService;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.TestChatModels;
import com.agentfoundry.mcp.McpBindingSpec;
import com.agentfoundry.mcp.McpServerConfig;
import com.agentfoundry.mcp.McpToolDescriptor;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.McpTransportType;
import com.agentfoundry.mcp.ToolExecutionResult;
import com.agentfoundry.mcp.ToolRegistry;
import com.agentfoundry.mcp.ToolResultTruncator;
import com.agentfoundry.model.LlmApiException;
import com.agentfoundry.model.LlmClient;
import com.agentfoundry.model.LlmProtocol;
import com.agentfoundry.model.LlmRequest;
import com.agentfoundry.runtime.api.AgentEvent;
import com.agentfoundry.runtime.api.AgentEventListener;
import com.agentfoundry.runtime.api.AgentRunResult;
import com.agentfoundry.runtime.api.AgentRunStatus;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.LlmResponse;
import com.agentfoundry.runtime.api.LlmRole;
import com.agentfoundry.runtime.api.LlmStreamHandler;
import com.agentfoundry.runtime.api.RunFailureCode;
import com.agentfoundry.runtime.api.RunRecorder;
import com.agentfoundry.runtime.api.TokenUsage;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.runtime.api.ToolChoice;
import com.agentfoundry.runtime.api.ToolDefinition;
import com.agentfoundry.skill.SkillDirectory;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.Consumer;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.atLeastOnce;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class AgentRunnerTest {

    @Mock
    private McpToolRouter mcpToolRouter;
    @Mock
    private RunRecorder recorder;

    @Mock
    private KnowledgeRetrievalService retrieval;

    @Mock
    private Consumer<KnowledgeTrace> traceSink;

    private AgentRunner runner;
    private final AgentDirectory agents = mock(AgentDirectory.class);
    private int contextWindow = 65536;
    private Integer outputLimit;

    @BeforeEach
    void setUp() {
        var server = new McpServerConfig(1L, "erp", McpTransportType.STREAMABLE_HTTP,
                "http://localhost:9000/mcp", Map.of(), "", 15);
        var registry = ToolRegistry.builder().registerServerTools(server,
                List.of(new McpToolDescriptor("get_order", "查询订单", Map.of())), null).build();
        org.mockito.Mockito.lenient().when(mcpToolRouter.resolveTools(any(), any(), org.mockito.ArgumentMatchers.anyBoolean()))
                .thenAnswer(call -> new McpToolRouter.Resolution(
                        call.<Boolean>getArgument(2) && !call.<List<?>>getArgument(0).isEmpty()
                                ? registry : ToolRegistry.empty(), Map.of()));
    }

    private void bind(LlmClient client) {
        runner = new AgentRunner(agents, mock(LlmModelDirectory.class),
                TestChatModels.factory(client, contextWindow, outputLimit),
                new RunContextBuilder(mcpToolRouter, retrieval, new ObjectMapper(), mock(SkillDirectory.class)));
    }

    @Test
    void deletedMcpIsExplainedWithoutGrantingAccessOrCopyingHistoryIntoSystemPrompt() {
        String name = "mcp_1__get_order";
        var question = LlmMessage.user("查订单");
        var invocation = LlmMessage.assistant(null, null, List.of(new ToolCall("order", name, "{\"id\":1001}")));
        var result = LlmMessage.toolResult("order", name, "运单 SF123456", false);
        var answer = LlmMessage.assistant("已发货", null, List.of());
        var history = List.of(question, invocation, result, answer);
        var agent = buildContext(5, 30, List.of(), "AUTO", false).agent();
        var input = new RunInput(100L, history, "物流进度呢", "物流进度呢", recorder, traceSink);
        when(mcpToolRouter.resolveTools(List.of(), Set.of(name), true)).thenReturn(
                new McpToolRouter.Resolution(ToolRegistry.empty(), Map.of(name, McpToolRouter.Unavailable.SERVER_MISSING)));
        useClient((req, handler, token) -> {
            assertThat(req.systemPrompt()).startsWith(agent.systemPrompt()).contains(name, "服务已删除", "不代表最新状态")
                    .doesNotContain("1001", "SF123456");
            assertThat(req.messages()).containsExactly(question, invocation, result, answer, LlmMessage.user("物流进度呢"));
            assertThat(req.tools()).isEmpty();
            return response();
        });
        assertThat(execute(new Turn(agent, input), null, null).status()).isEqualTo(AgentRunStatus.COMPLETED);
        verify(mcpToolRouter, never()).execute(any(), any(), anyInt(), any());
    }

    @Test
    void availableHistoricalToolNeedsNoNoticeAndRemainsCallable() {
        var agent = buildContext(5, 30).agent();
        var history = List.of(LlmMessage.user("查订单"),
                LlmMessage.assistant(null, null, List.of(new ToolCall("order", "mcp_1__get_order", "{}"))),
                LlmMessage.toolResult("order", "mcp_1__get_order", "已发货", false));
        useClient((req, handler, token) -> {
            assertThat(req.systemPrompt()).isEqualTo(agent.systemPrompt());
            assertThat(req.messages()).startsWith(history.toArray(LlmMessage[]::new));
            assertThat(req.tools()).extracting(ToolDefinition::name).containsExactly("mcp_1__get_order");
            return response();
        });
        var input = new RunInput(100L, history, "继续", "继续", recorder, traceSink);
        assertThat(execute(new Turn(agent, input), null, null).status()).isEqualTo(AgentRunStatus.COMPLETED);
    }

    @Test
    void multiStepToolCallLoopCompletesAndPersistsMetrics() {
        AtomicInteger callIndex = new AtomicInteger(0);
        LlmClient stubClient = new StubOpenAiClient((req, handler, token) -> {
            assertThat(req.messages().getFirst().content()).contains("参考正文", "查一下 1001 订单");
            assertThat(req.systemPrompt()).doesNotContain("参考正文");
            assertThat(req.tools()).extracting(ToolDefinition::name).containsExactly("mcp_1__get_order");
            int step = callIndex.incrementAndGet();
            if (step == 1) {
                handler.onReasoningDelta("先查询订单");
                return new LlmResponse(
                        "",
                        "先查询订单",
                        List.of(new ToolCall("tc_1", "mcp_1__get_order", "{\"id\":\"1001\"}")),
                        "tool_calls",
                        new TokenUsage(100, 20)
                );
            }
            handler.onTextDelta("订单 1001 已签收。");
            return new LlmResponse(
                    "订单 1001 已签收。",
                    "",
                    List.of(),
                    "stop",
                    new TokenUsage(150, 30)
            );
        });

        bind(stubClient);

        when(mcpToolRouter.execute(any(), any(), anyInt(), any()))
                .thenReturn(new ToolExecutionResult(false, "{\"status\":\"signed\"}", 18L, "erp / get_order"));

        List<AgentEvent> events = new ArrayList<>();
        var ctx = buildContext(5, 30, List.of(3L), "AUTO", true);
        var token = CancellationToken.none();
        when(retrieval.search(List.of(3L), ctx.rawQuestion(), 5, 0.3, 6000, token))
                .thenReturn(List.of(new KnowledgeHit(3, "手册", 7, "订单", 9, 0, "第 1 页", "参考正文", 0.94)));
        AgentRunResult result = execute(ctx, events::add, token);
        verify(retrieval).search(List.of(3L), ctx.rawQuestion(), 5, 0.3, 6000, token);
        verify(traceSink).accept(argThat(trace -> trace.status().equals("HIT")
                && trace.hits().getFirst().score() == 0.94 && !trace.toString().contains("参考正文")));
        assertThat(ctx.currentUserPrompt()).doesNotContain("参考正文");

        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(result.stepsCount()).isEqualTo(2);
        assertThat(result.toolCallsCount()).isEqualTo(1);
        assertThat(result.promptTokens()).isEqualTo(250);
        assertThat(result.completionTokens()).isEqualTo(50);
        assertThat(result.finalText()).isEqualTo("订单 1001 已签收。");
        assertThat(events).extracting(AgentEvent::eventType).containsExactly(
                "retrieval_started",
                "step_started",
                "reasoning_delta",
                "tool_call_started",
                "tool_call_finished",
                "step_finished",
                "step_started",
                "text_delta",
                "step_finished",
                "run_completed"
        );
        var steps = events.stream().filter(AgentEvent.StepFinished.class::isInstance)
                .map(AgentEvent.StepFinished.class::cast).toList();
        AgentEvent.StepFinished firstStep = steps.getFirst();
        assertThat(firstStep.step()).isEqualTo(1);
        assertThat(firstStep.finishReason()).isEqualTo("tool_calls");
        assertThat(firstStep.promptTokens()).isEqualTo(100);
        assertThat(firstStep.completionTokens()).isEqualTo(20);
        assertThat(firstStep.toolCallsCount()).isEqualTo(1);
        assertThat(firstStep.contextCompacted()).isFalse();
        AgentEvent.StepFinished secondStep = steps.getLast();
        assertThat(secondStep.step()).isEqualTo(2);
        assertThat(secondStep.finishReason()).isEqualTo("stop");
        assertThat(secondStep.toolCallsCount()).isZero();
        AgentEvent.ToolCallStarted startedTool = events.stream().filter(AgentEvent.ToolCallStarted.class::isInstance)
                .map(AgentEvent.ToolCallStarted.class::cast).findFirst().orElseThrow();
        assertThat(startedTool.toolName()).isEqualTo("get_order");
        assertThat(startedTool.displayName()).isEqualTo("erp / get_order");
        verify(recorder, atLeastOnce()).recordMessage(argThat(m -> m.role() == LlmRole.ASSISTANT));
        verify(recorder).recordResult(result);
    }

    @Test
    void mixedMcpCallsRespectSerialBarriersAndReturnResultsInModelOrder() {
        var server = new McpServerConfig(1L, "erp", McpTransportType.STREAMABLE_HTTP,
                "http://localhost:9000/mcp", Map.of(), "", 15);
        var registry = ToolRegistry.builder().registerServerTools(server, List.of(
                new McpToolDescriptor("detail", "查询详情", Map.of(), true),
                new McpToolDescriptor("update", "更新", Map.of(), false),
                new McpToolDescriptor("unknown", "未声明", Map.of())
        ), null).build();
        when(mcpToolRouter.resolveTools(any(), any(), eq(true)))
                .thenReturn(new McpToolRouter.Resolution(registry, Map.of()));

        var calls = List.of(
                new ToolCall("a", "mcp_1__detail", "{\"id\":1}"),
                new ToolCall("b", "mcp_1__detail", "{\"id\":2}"),
                new ToolCall("c", "mcp_1__detail", "{\"id\":3}"),
                new ToolCall("write", "mcp_1__update", "{}"),
                new ToolCall("unknown", "mcp_1__unknown", "{}"),
                new ToolCall("d", "mcp_1__detail", "{\"id\":4}"),
                new ToolCall("e", "mcp_1__detail", "{\"id\":5}")
        );
        var firstBatch = new CountDownLatch(3);
        var secondBatch = new CountDownLatch(2);
        var fastResults = new CountDownLatch(2);
        when(mcpToolRouter.execute(eq(registry), any(), anyInt(), any())).thenAnswer(inv -> {
            ToolCall call = inv.getArgument(1);
            if (call.name().equals("mcp_1__detail")) {
                var started = List.of("a", "b", "c").contains(call.id()) ? firstBatch : secondBatch;
                started.countDown();
                assertThat(started.await(3, TimeUnit.SECONDS)).isTrue();
                if (call.id().equals("a")) assertThat(fastResults.await(3, TimeUnit.SECONDS)).isTrue();
            }
            return new ToolExecutionResult(false, "result-" + call.id(), 1, call.name());
        });

        var expected = calls.stream()
                .map(call -> LlmMessage.toolResult(call.id(), call.name(), "result-" + call.id(), false))
                .toList();
        useClient((request, handler, token) -> {
            if (request.messages().size() == 1) return response(calls.toArray(ToolCall[]::new));
            assertThat(request.messages().get(1).toolCalls()).isEqualTo(calls);
            assertThat(request.messages().subList(2, request.messages().size())).isEqualTo(expected);
            return response();
        });
        var timeline = new ArrayList<String>();
        var result = execute(buildContext(5, 30), event -> {
            if (event instanceof AgentEvent.ToolCallStarted tool) {
                timeline.add("start-" + tool.toolCallId());
            } else if (event instanceof AgentEvent.ToolCallFinished tool) {
                timeline.add("finish-" + tool.toolCallId());
                if (List.of("b", "c").contains(tool.toolCallId())) fastResults.countDown();
            }
        }, null);

        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(result.stepsCount()).isEqualTo(2);
        assertThat(result.toolCallsCount()).isEqualTo(calls.size());
        assertThat(timeline).hasSize(14).startsWith("start-a", "start-b", "start-c");
        assertThat(timeline.subList(3, 5)).containsExactlyInAnyOrder("finish-b", "finish-c");
        assertThat(timeline.subList(5, 12)).containsExactly(
                "finish-a", "start-write", "finish-write", "start-unknown", "finish-unknown", "start-d", "start-e");
        assertThat(timeline.subList(12, 14)).containsExactlyInAnyOrder("finish-d", "finish-e");
        var recorded = ArgumentCaptor.forClass(LlmMessage.class);
        verify(recorder, atLeastOnce()).recordMessage(recorded.capture());
        assertThat(recorded.getAllValues()).filteredOn(message -> message.role() == LlmRole.TOOL)
                .isEqualTo(expected);
    }

    @Test
    void maxStepsExceededTriggersCircuitBreakerWithoutExecutingFinalStepTools() {
        List<List<ToolDefinition>> seenTools = new ArrayList<>();
        List<ToolChoice> seenToolChoices = new ArrayList<>();
        LlmClient infiniteToolClient = new StubOpenAiClient((req, handler, token) -> {
            seenTools.add(req.tools());
            seenToolChoices.add(req.toolChoice());
            return new LlmResponse(
                    "",
                    "",
                    List.of(new ToolCall("tc_loop", "mcp_1__get_order", "{}")),
                    "tool_calls",
                    new TokenUsage(50, 10)
            );
        });

        bind(infiniteToolClient);

        when(mcpToolRouter.execute(any(), any(), anyInt(), any()))
                .thenReturn(new ToolExecutionResult(false, "ok", 5L, "erp / get_order"));

        List<AgentEvent> events = new ArrayList<>();
        AgentRunResult result = execute(buildContext(2, 30), events::add, CancellationToken.none());

        assertThat(result.status()).isEqualTo(AgentRunStatus.MAX_STEPS_EXCEEDED);
        assertThat(result.stepsCount()).isEqualTo(2);
        assertThat(result.toolCallsCount()).isEqualTo(1);
        assertThat(seenTools).hasSize(2);
        assertThat(seenTools.get(0)).hasSize(1);
        assertThat(seenTools.get(1)).hasSize(1);
        assertThat(seenToolChoices).containsExactly(
                ToolChoice.AUTO,
                ToolChoice.NONE
        );
        verify(mcpToolRouter, times(1)).execute(any(), any(), anyInt(), any());
        assertThat(events.getLast()).isInstanceOf(AgentEvent.RunFailed.class);
        assertThat(((AgentEvent.RunFailed) events.getLast()).errorCode()).isEqualTo(RunFailureCode.MAX_STEPS_EXCEEDED);
    }

    @Test
    void finalStepGracefullyFinalizesWithToolChoiceNoneAndRecencyReminder() {
        AtomicInteger step = new AtomicInteger();
        LlmClient client = new StubOpenAiClient((req, handler, token) -> {
            int current = step.incrementAndGet();
            if (current == 1) {
                assertThat(req.tools()).extracting(ToolDefinition::name).containsExactly("mcp_1__get_order");
                assertThat(req.toolChoice()).isEqualTo(ToolChoice.AUTO);
                return new LlmResponse("", "", List.of(new ToolCall("tc_1", "mcp_1__get_order", "{\"id\":\"1001\"}")),
                        "tool_calls", new TokenUsage(40, 10, 0));
            }
            // Preserves system prompt + tools prefix for prompt cache hits, enforces tool_choice=none,
            // and appends a non-persisted trailing user reminder right after tool results.
            assertThat(req.tools()).extracting(ToolDefinition::name).containsExactly("mcp_1__get_order");
            assertThat(req.toolChoice()).isEqualTo(ToolChoice.NONE);
            assertThat(req.messages().getLast().role()).isEqualTo(com.agentfoundry.runtime.api.LlmRole.USER);
            assertThat(req.messages().getLast().content()).contains("禁止再调用任何工具");
            handler.onTextDelta("根据已查到的结果，订单 1001 处理中。");
            return new LlmResponse("根据已查到的结果，订单 1001 处理中。", "", List.of(), "stop", new TokenUsage(60, 15, 45));
        });

        bind(client);
        when(mcpToolRouter.execute(any(), any(), anyInt(), any()))
                .thenReturn(new ToolExecutionResult(false, "{\"status\":\"processing\"}", 5L, "erp / get_order"));

        List<AgentEvent> events = new ArrayList<>();
        AgentRunResult result = execute(buildContext(2, 30), events::add, CancellationToken.none());

        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(result.stepsCount()).isEqualTo(2);
        assertThat(result.toolCallsCount()).isEqualTo(1);
        assertThat(result.finalText()).contains("订单 1001 处理中");
        assertThat(events.getLast()).isInstanceOf(AgentEvent.RunCompleted.class);
        assertThat(((AgentEvent.RunCompleted) events.getLast()).cachedPromptTokens()).isEqualTo(45);
    }

    @Test
    void explicitEffortRejectionFallsBackOnceAndStaysOffForFollowingSteps() {
        var calls = new java.util.ArrayList<Boolean>();
        var client = new StubOpenAiClient((req, handler, token) -> {
            calls.add(req.lowReasoningEffort());
            if (calls.size() == 1) throw new LlmApiException(422, false, "unsupported reasoning_effort");
            if (calls.size() == 2) return new LlmResponse("", "", List.of(new ToolCall("tc", "mcp_1__get_order", "{}")),
                    "tool_calls", TokenUsage.ZERO);
            return new LlmResponse("ok", "", List.of(), "stop", TokenUsage.ZERO);
        });
        bind(client);
        when(mcpToolRouter.execute(any(), any(), anyInt(), any()))
                .thenReturn(new ToolExecutionResult(false, "ok", 5L, "erp / get_order"));
        var result = execute(buildContext(3, 30, List.of(), "AUTO", true, true),
                AgentEventListener.NOOP, CancellationToken.none());
        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(calls).containsExactly(true, false, false);
    }

    @Test
    void effortRejectionNeverReplaysAfterAReasoningDelta() {
        var calls = new AtomicInteger();
        var client = new StubOpenAiClient((req, handler, token) -> {
            calls.incrementAndGet();
            handler.onReasoningDelta("partial");
            throw new LlmApiException(400, false, "invalid reasoning_effort");
        });
        bind(client);
        var result = execute(buildContext(1, 30, List.of(), "AUTO", true, true),
                AgentEventListener.NOOP, CancellationToken.none());
        assertThat(result.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(calls.get()).isEqualTo(1);
    }

    @Test
    void finalStepFallsBackToOmittingToolsWhenProviderRejectsToolChoiceNone() {
        AtomicInteger callIndex = new AtomicInteger();
        LlmClient client = new StubOpenAiClient((req, handler, token) -> {
            int n = callIndex.incrementAndGet();
            if (n == 1) {
                return new LlmResponse("", "", List.of(new ToolCall("tc_1", "mcp_1__get_order", "{}")),
                        "tool_calls", new TokenUsage(40, 10));
            }
            if (n == 2) {
                assertThat(req.toolChoice()).isEqualTo(ToolChoice.NONE);
                throw new LlmApiException(400, false, "tool_choice none is not supported");
            }
            assertThat(req.tools()).isEmpty();
            assertThat(req.toolChoice()).isEqualTo(ToolChoice.AUTO);
            assertThat(req.systemPrompt()).contains("最后一步");
            assertThat(req.messages().getLast().content()).contains("禁止再调用任何工具");
            return new LlmResponse("降级总结成功。", "", List.of(), "stop", new TokenUsage(50, 12));
        });

        bind(client);
        when(mcpToolRouter.execute(any(), any(), anyInt(), any()))
                .thenReturn(new ToolExecutionResult(false, "{\"status\":\"running\"}", 5L, "erp / get_order"));

        AgentRunResult result = execute(buildContext(2, 30), AgentEventListener.NOOP, CancellationToken.none());
        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(result.finalText()).isEqualTo("降级总结成功。");
        assertThat(callIndex.get()).isEqualTo(3);
    }

    @Test
    void loopGuardAllowsProgressingPollingCallsBeyondStagnantLimit() {
        AtomicInteger step = new AtomicInteger();
        LlmClient pollingClient = new StubOpenAiClient((req, handler, token) -> {
            int current = step.incrementAndGet();
            if (current <= 3) {
                return new LlmResponse("", "",
                        List.of(new ToolCall("tc_" + current, "mcp_1__get_order", "{\"waitSeconds\":15}")),
                        "tool_calls", new TokenUsage(40, 10));
            }
            return new LlmResponse("轮询完成。", "", List.of(), "stop", new TokenUsage(60, 12));
        });

        bind(pollingClient);
        AtomicInteger pollCount = new AtomicInteger();
        when(mcpToolRouter.execute(any(), any(), anyInt(), any())).thenAnswer(inv -> {
            int n = pollCount.incrementAndGet();
            return new ToolExecutionResult(false, "{\"state\":\"running\",\"remainingMs\":" + (30000 - n * 10000) + "}", 5L, "erp / get_order");
        });

        AgentRunResult result = execute(buildContext(5, 30), AgentEventListener.NOOP, CancellationToken.none());
        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(result.toolCallsCount()).isEqualTo(3);
        verify(mcpToolRouter, times(3)).execute(any(), any(), anyInt(), any());
    }

    @Test
    void retriesRetryableErrorBeforeFirstByteAndStopsOnCancellation() {
        AtomicInteger attempts = new AtomicInteger(0);
        LlmClient flakyClient = new StubOpenAiClient((req, handler, token) -> {
            if (attempts.incrementAndGet() == 1) {
                throw new LlmApiException(429, true, "Rate limited");
            }
            handler.onTextDelta("恢复成功");
            return new LlmResponse("恢复成功", "", List.of(), "stop", new TokenUsage(10, 5));
        });

        bind(flakyClient);

        var ctx = buildContext(3, 30, List.of(9L), "AUTO", true);
        var token = CancellationToken.none();
        AgentRunResult recovered = execute(ctx, AgentEventListener.NOOP, token);
        verify(retrieval).search(List.of(9L), ctx.rawQuestion(), 5, 0.3, 6000, token);
        assertThat(recovered.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(attempts.get()).isEqualTo(2);

        CancellationToken cancelled = new CancellationToken();
        cancelled.cancel();
        List<AgentEvent> cancelEvents = new ArrayList<>();
        AgentRunResult stopped = execute(buildContext(3, 30), cancelEvents::add, cancelled);
        assertThat(stopped.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(((AgentEvent.RunFailed) cancelEvents.getLast()).errorCode()).isEqualTo(RunFailureCode.CANCELLED);
    }

    @Test
    void retrievalFailureOrCancellationStopsBeforeChat() {
        LlmClient client = new StubOpenAiClient((req, handler, token) -> {
            throw new AssertionError("检索失败或取消后不应调用对话模型");
        });
        bind(client);
        var ctx = buildContext(3, 30, List.of(9L), "AUTO", true);
        for (boolean cancel : List.of(false, true)) {
            CancellationToken token = CancellationToken.none();
            when(retrieval.search(List.of(9L), ctx.rawQuestion(), 5, 0.3, 6000, token)).thenAnswer(call -> {
                if (cancel) token.cancel();
                throw new IllegalStateException("private");
            });
            var events = new ArrayList<AgentEvent>();
            var result = execute(ctx, events::add, token);
            assertThat(result.status()).isEqualTo(AgentRunStatus.FAILED);
            assertThat(events.toString()).doesNotContain("private");
            assertThat(((AgentEvent.RunFailed) events.getLast()).errorCode())
                    .isEqualTo(cancel ? RunFailureCode.CANCELLED : "KNOWLEDGE_ERROR");
        }
    }

    @Test
    void preservesTheEndOfTruncatedRemoteLogsInHistoryAndTheNextStep() {
        String log = "header" + "x".repeat(9000) + "final-error";
        when(mcpToolRouter.execute(any(), any(), anyInt(), any())).thenAnswer(call ->
                new ToolExecutionResult(false, ToolResultTruncator.truncate(log, call.getArgument(2)), 1, "erp"));
        useClient((request, handler, token) -> {
            if (request.messages().size() == 1) return response(new ToolCall("log", "mcp_1__get_order", "{}"));
            assertThat(request.messages().getLast().content()).hasSizeLessThanOrEqualTo(8000)
                    .startsWith("header").endsWith("final-error");
            return response();
        });
        assertThat(execute(buildContext(3, 10), null, null).status()).isEqualTo(AgentRunStatus.COMPLETED);
        verify(recorder).recordMessage(argThat(message -> message.role() == LlmRole.TOOL
                && message.content().endsWith("final-error")));
    }

    @Test
    void automaticRetrievalSharesTheRunDeadlineWithInference() {
        useClient((request, handler, token) -> { throw new AssertionError("检索超时后不应调用模型"); });
        var turn = buildContext(3, 1, List.of(9L), "AUTO", false);
        var token = new CancellationToken();
        var cancelled = new java.util.concurrent.CountDownLatch(1);
        token.onCancel(cancelled::countDown);
        when(retrieval.search(List.of(9L), turn.rawQuestion(), 5, 0.3, 6000, token)).thenAnswer(call -> {
            assertThat(cancelled.await(4, java.util.concurrent.TimeUnit.SECONDS)).isTrue();
            return List.of();
        });
        var events = new ArrayList<AgentEvent>();
        var result = execute(turn, events::add, token);
        assertThat(result.status()).isEqualTo(AgentRunStatus.TIMEOUT);
        assertThat(result.stepsCount()).isZero();
        assertThat(events).extracting(AgentEvent::eventType).containsExactly("retrieval_started", "run_failed");
        verify(recorder).recordResult(result);
        verifyNoInteractions(traceSink);
    }

    @Test
    void streamFailureAfterToolResultDoesNotRetryOrRepeatTool() {
        AtomicInteger requests = new AtomicInteger();
        LlmClient client = new StubOpenAiClient((req, handler, token) -> {
            if (requests.incrementAndGet() == 1) {
                return new LlmResponse("", "", List.of(new ToolCall("tc_1", "mcp_1__get_order", "{}")),
                        "tool_calls", new TokenUsage(10, 2));
            }
            handler.onTextDelta("订单查询");
            throw new LlmApiException(503, true, "连接中断");
        });
        bind(client);
        when(mcpToolRouter.execute(any(), any(), anyInt(), any()))
                .thenReturn(new ToolExecutionResult(false, "ok", 1L, "订单"));
        List<AgentEvent> events = new ArrayList<>();
        AgentRunResult result = execute(buildContext(5, 30), events::add, CancellationToken.none());
        assertThat(result.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(requests.get()).isEqualTo(2);
        assertThat(result.toolCallsCount()).isEqualTo(1);
        verify(mcpToolRouter).execute(any(), any(), anyInt(), any());
        assertThat(events.getLast()).isInstanceOf(AgentEvent.RunFailed.class);
    }

    @Test
    void cancellationDuringToolPreventsFollowingToolAndModelRequest() {
        AtomicInteger requests = new AtomicInteger();
        CancellationToken cancellation = new CancellationToken();
        LlmClient client = new StubOpenAiClient((req, handler, token) -> {
            requests.incrementAndGet();
            return new LlmResponse("", "", List.of(
                    new ToolCall("tc_1", "mcp_1__get_order", "{}"),
                    new ToolCall("tc_2", "mcp_1__get_order", "{}")), "tool_calls", new TokenUsage(10, 2));
        });
        bind(client);
        when(mcpToolRouter.execute(any(), any(), anyInt(), any())).thenAnswer(invocation -> {
            cancellation.cancel();
            return new ToolExecutionResult(true, "工具调用已取消", 1L, "订单");
        });
        List<AgentEvent> events = new ArrayList<>();
        AgentRunResult result = execute(buildContext(5, 30), events::add, cancellation);
        assertThat(result.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(result.toolCallsCount()).isZero();
        assertThat(requests.get()).isEqualTo(1);
        verify(mcpToolRouter).execute(any(), any(), anyInt(), any());
        verify(recorder, never()).recordMessage(argThat(m -> m.role() == LlmRole.TOOL));
        assertThat(events).noneMatch(AgentEvent.ToolCallFinished.class::isInstance);
        assertThat(((AgentEvent.RunFailed) events.getLast()).errorCode()).isEqualTo(RunFailureCode.CANCELLED);
    }

    @Test
    void cancellationDuringFinalStepToolDoesNotMisclassifyAsMaxStepsExceeded() {
        CancellationToken cancellation = new CancellationToken();
        LlmClient client = new StubOpenAiClient((req, handler, token) -> new LlmResponse(
                "", "", List.of(new ToolCall("tc_last", "mcp_1__get_order", "{}")),
                "tool_calls", new TokenUsage(10, 2)));
        bind(client);
        when(mcpToolRouter.execute(any(), any(), anyInt(), any())).thenAnswer(invocation -> {
            cancellation.cancel();
            return new ToolExecutionResult(true, "工具调用已取消", 1L, "订单");
        });

        List<AgentEvent> events = new ArrayList<>();
        AgentRunResult result = execute(buildContext(2, 30), events::add, cancellation);

        assertThat(result.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(result.toolCallsCount()).isZero();
        assertThat(((AgentEvent.RunFailed) events.getLast()).errorCode()).isEqualTo(RunFailureCode.CANCELLED);
        verify(recorder, never()).recordMessage(argThat(m -> m.role() == LlmRole.TOOL));
    }

    @Test
    void truncatedTextResponseAppendsVisibleNotice() {
        useClient((req, handler, token) -> {
            handler.onTextDelta("这是一段很长的回答");
            return new LlmResponse("这是一段很长的回答", "", List.of(), "length", new TokenUsage(30, 100));
        });

        List<AgentEvent> events = new ArrayList<>();
        AgentRunResult result = execute(buildContext(3, 30), events::add, CancellationToken.none());

        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(result.finalText()).startsWith("这是一段很长的回答").contains("最大输出长度限制");
        assertThat(events).filteredOn(AgentEvent.TextDelta.class::isInstance)
                .extracting(e -> ((AgentEvent.TextDelta) e).delta())
                .anyMatch(delta -> delta.contains("最大输出长度限制"));
    }

    @Test
    void truncatedToolCallFailsWithoutExecutingTool() {
        useClient((req, handler, token) -> new LlmResponse(
                "",
                "",
                List.of(new ToolCall("tc_cut", "mcp_1__get_order", "{\"id\":\"10")),
                "max_tokens",
                new TokenUsage(30, 100)
        ));

        List<AgentEvent> events = new ArrayList<>();
        AgentRunResult result = execute(buildContext(3, 30), events::add, CancellationToken.none());

        assertThat(result.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(result.toolCallsCount()).isZero();
        verify(mcpToolRouter, never()).execute(any(), any(), anyInt(), any());
        assertThat(((AgentEvent.RunFailed) events.getLast()).errorCode()).isEqualTo(RunFailureCode.LLM_ERROR);
    }

    @Test
    void incompleteStreamRetriesBeforeFirstByteAndFailsAfterStreaming() {
        AtomicInteger attempts = new AtomicInteger();
        useClient((req, handler, token) -> {
            if (attempts.incrementAndGet() == 1) {
                return new LlmResponse("", "", List.of(), null, TokenUsage.ZERO, false);
            }
            handler.onTextDelta("完整回复");
            return new LlmResponse("完整回复", "", List.of(), "stop", new TokenUsage(10, 5), true);
        });
        AgentRunResult recovered = execute(buildContext(3, 30), AgentEventListener.NOOP, CancellationToken.none());
        assertThat(recovered.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(attempts.get()).isEqualTo(2);

        AtomicInteger postStreamAttempts = new AtomicInteger();
        useClient((req, handler, token) -> {
            postStreamAttempts.incrementAndGet();
            handler.onTextDelta("半截回复");
            return new LlmResponse("半截回复", "", List.of(), null, TokenUsage.ZERO, false);
        });
        List<AgentEvent> events = new ArrayList<>();
        AgentRunResult failed = execute(buildContext(3, 30), events::add, CancellationToken.none());
        assertThat(failed.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(postStreamAttempts.get()).isEqualTo(1);
        assertThat(((AgentEvent.RunFailed) events.getLast()).errorCode()).isEqualTo(RunFailureCode.LLM_ERROR);
    }

    @Test
    void loopGuardBlocksRepeatedIdenticalToolCallsAndGuidesRecovery() {
        AtomicInteger step = new AtomicInteger();
        useClient((req, handler, token) -> switch (step.incrementAndGet()) {
            case 1 -> response(new ToolCall("tc_1", "mcp_1__get_order", "{\"a\":1,\"b\":2}"));
            case 2 -> response(new ToolCall("tc_2", "mcp_1__get_order", "{\"b\":2,\"a\":1}"));
            case 3 -> response(new ToolCall("tc_3", "mcp_1__get_order", "{\"a\":1,\"b\":2}"));
            default -> {
                assertThat(req.messages().getLast().isToolError()).isTrue();
                assertThat(req.messages().getLast().content()).contains("重复调用");
                yield response();
            }
        });
        when(mcpToolRouter.execute(any(), any(), anyInt(), any()))
                .thenReturn(new ToolExecutionResult(false, "{\"status\":\"ok\"}", 5L, "erp / get_order"));

        AgentRunResult result = execute(buildContext(6, 30), AgentEventListener.NOOP, CancellationToken.none());

        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(result.stepsCount()).isEqualTo(4);
        assertThat(result.toolCallsCount()).isEqualTo(2);
        verify(mcpToolRouter, times(2)).execute(any(), any(), anyInt(), any());
    }

    @Test
    void loopGuardBlocksToolAfterConsecutiveFailures() {
        AtomicInteger step = new AtomicInteger();
        useClient((req, handler, token) -> switch (step.incrementAndGet()) {
            case 1 -> response(new ToolCall("tc_1", "mcp_1__get_order", "{\"id\":\"1\"}"));
            case 2 -> response(new ToolCall("tc_2", "mcp_1__get_order", "{\"id\":\"2\"}"));
            case 3 -> response(new ToolCall("tc_3", "mcp_1__get_order", "{\"id\":\"3\"}"));
            case 4 -> response(new ToolCall("tc_4", "mcp_1__get_order", "{\"id\":\"4\"}"));
            default -> {
                assertThat(req.messages().getLast().isToolError()).isTrue();
                assertThat(req.messages().getLast().content()).contains("连续多次调用失败");
                yield response();
            }
        });
        when(mcpToolRouter.execute(any(), any(), anyInt(), any()))
                .thenReturn(new ToolExecutionResult(true, "上游报错", 5L, "erp / get_order"));

        AgentRunResult result = execute(buildContext(6, 30), AgentEventListener.NOOP, CancellationToken.none());

        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(result.stepsCount()).isEqualTo(5);
        assertThat(result.toolCallsCount()).isEqualTo(3);
        verify(mcpToolRouter, times(3)).execute(any(), any(), anyInt(), any());
    }

    @Test
    void compactsOlderToolOutputsWhenApproachingModelContextWindow() {
        contextWindow = 1600;
        outputLimit = 256;
        AtomicInteger step = new AtomicInteger();
        useClient((req, handler, token) -> switch (step.incrementAndGet()) {
            case 1 -> response(new ToolCall("tc_1", "mcp_1__get_order", "{\"id\":\"1\"}"));
            case 2 -> response(new ToolCall("tc_2", "mcp_1__get_order", "{\"id\":\"2\"}"));
            default -> {
                // Step 1's large tool result should be masked in step 3's request view, while step 2 stays raw
                assertThat(req.messages().get(2).content()).contains("已折叠较早的工具输出");
                assertThat(req.messages().get(4).content()).contains("SECOND_TOOL_RAW");
                yield response();
            }
        });
        when(mcpToolRouter.execute(any(), any(), anyInt(), any()))
                .thenReturn(new ToolExecutionResult(false, "FIRST_TOOL_" + "a".repeat(3200), 5L, "erp / get_order"))
                .thenReturn(new ToolExecutionResult(false, "SECOND_TOOL_RAW_" + "b".repeat(1000), 5L, "erp / get_order"));

        List<AgentEvent> events = new ArrayList<>();
        AgentRunResult result = execute(buildContext(5, 30), events::add, CancellationToken.none());

        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(events).filteredOn(AgentEvent.StepFinished.class::isInstance)
                .map(AgentEvent.StepFinished.class::cast)
                .anyMatch(sf -> sf.step() == 3 && sf.contextCompacted());
    }

    @Test
    void subsequentStepPassesRemainingRunTimeoutBudget() {
        List<Integer> seenTimeouts = new ArrayList<>();
        AtomicInteger step = new AtomicInteger();
        LlmClient client = new StubOpenAiClient((req, handler, token) -> {
            seenTimeouts.add(req.timeoutSeconds());
            if (step.incrementAndGet() == 1) {
                return new LlmResponse("", "", List.of(new ToolCall("tc_1", "mcp_1__get_order", "{}")),
                        "tool_calls", new TokenUsage(10, 2));
            }
            return new LlmResponse("完成", "", List.of(), "stop", new TokenUsage(10, 2));
        });
        bind(client);
        when(mcpToolRouter.execute(any(), any(), anyInt(), any())).thenAnswer(invocation -> {
            Thread.sleep(1100L);
            return new ToolExecutionResult(false, "ok", 1100L, "erp / get_order");
        });

        AgentRunResult result = execute(buildContext(3, 5), AgentEventListener.NOOP, CancellationToken.none());

        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(seenTimeouts).hasSize(2);
        assertThat(seenTimeouts.get(0)).isEqualTo(5);
        assertThat(seenTimeouts.get(1)).isLessThan(5).isGreaterThan(0);
    }

    @Test
    void timeoutCancelsActiveModelRequest() {
        LlmClient client = new StubOpenAiClient((req, handler, token) -> {
            var cancelled = new java.util.concurrent.CountDownLatch(1);
            token.onCancel(cancelled::countDown);
            try {
                if (!cancelled.await(5, java.util.concurrent.TimeUnit.SECONDS)) {
                    throw new IllegalStateException("超时取消未触发");
                }
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                throw new IllegalStateException(ex);
            }
            throw new LlmApiException(408, true, "请求取消");
        });
        bind(client);
        List<AgentEvent> events = new ArrayList<>();
        AgentRunResult result = execute(buildContext(5, 1), events::add, CancellationToken.none());
        assertThat(result.status()).isEqualTo(AgentRunStatus.TIMEOUT);
        assertThat(((AgentEvent.RunFailed) events.getLast()).errorCode()).isEqualTo(RunFailureCode.TIMEOUT);
        verify(recorder).recordResult(result);
        assertThat(result.stepsCount()).isOne();
    }

    @Test
    void consultsKnowledgeAfterBusinessToolAndKeepsOnlyRemoteCallsDuringReplay() {
        var context = toolContext(true);
        var remote = new ToolCall("order", "mcp_1__get_order", "{}");
        var events = new ArrayList<AgentEvent>();
        var attempt = new AtomicInteger();
        useClient((req, handler, token) -> {
            assertThat(req.tools()).extracting(ToolDefinition::name)
                    .containsExactlyInAnyOrder("knowledge_search", "mcp_1__get_order");
            assertThat(req.messages().getFirst().content()).isEqualTo(context.currentUserPrompt());
            return switch (attempt.incrementAndGet()) {
                case 1 -> response(remote);
                case 2 -> {
                    assertThat(req.messages().getLast().content()).isEqualTo("上海");
                    yield response(search("s1", "上海标准-私密查询"), new ToolCall("order2", remote.name(), "{}"));
                }
                case 3 -> {
                    assertThat(req.messages().toString()).contains("内部资料", "上海标准-私密查询");
                    throw new LlmApiException(503, true, "内部资料");
                }
                case 4 -> response(search("s2", "特殊情况-私密查询"));
                default -> {
                    assertThat(req.messages().getLast().content()).contains("补充资料", "\"id\":2");
                    yield response();
                }
            };
        });
        when(mcpToolRouter.execute(any(), any(), anyInt(), any()))
                .thenReturn(new ToolExecutionResult(false, "上海", 1L, "erp / get_order"));
        when(retrieval.searchForAgent(eq(5L), eq(List.of(3L)), eq("上海标准-私密查询"), eq(5), eq(0.3), any()))
                .thenReturn(List.of(new KnowledgeHit(3, "手册", 7, "制度", 9, 0, "第一页", "内部资料", 0.94)));
        when(retrieval.searchForAgent(eq(5L), eq(List.of(3L)), eq("特殊情况-私密查询"), eq(5), eq(0.3), any()))
                .thenReturn(List.of(new KnowledgeHit(3, "手册", 7, "制度", 10, 1, "第二页", "补充资料", 0.86)));

        var rows = new ArrayList<LlmMessage>();
        doAnswer(inv -> {
            rows.add(inv.getArgument(0));
            return null;
        }).when(recorder).recordMessage(any());

        var result = execute(context, events::add, CancellationToken.none());
        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(result.stepsCount()).isEqualTo(4);
        assertThat(result.toolCallsCount()).isEqualTo(4);
        verify(mcpToolRouter, times(2)).execute(any(), any(), anyInt(), any());
        verify(retrieval, times(2)).searchForAgent(eq(5L), any(), any(), anyInt(), eq(0.3), any());
        assertThat(rows).hasSize(8);
        var json = new ObjectMapper();
        var trace = ArgumentCaptor.forClass(KnowledgeTrace.class);
        verify(traceSink, times(3)).accept(trace.capture());
        assertThat(events + json.writeValueAsString(rows) + trace.getAllValues())
                .doesNotContain("私密查询", "内部资料", "补充资料");
        var parsed = trace.getValue();
        assertThat(parsed.calls()).extracting(KnowledgeTrace.Call::status).containsExactly("HIT", "HIT");
        assertThat(parsed.hits()).extracting(KnowledgeTrace.Source::id).containsExactly(1, 2);
        assertThat(rows).filteredOn(r -> r.role() == LlmRole.TOOL && KnowledgeSearchTool.NAME.equals(r.toolName()))
                .hasSize(2)
                .allSatisfy(r -> assertThat(r.content()).doesNotContain("内部资料", "补充资料"));
    }

    @Test
    void toolModeWithoutMcpMayAnswerDirectlyAndUnboundRunsExposeNoTool() {
        var ctx = toolContext(false);
        var expectTool = new java.util.concurrent.atomic.AtomicBoolean(true);
        useClient((req, handler, token) -> {
            assertThat(req.tools()).hasSize(expectTool.get() ? 1 : 0);
            return response();
        });
        assertThat(execute(ctx, null, null).status()).isEqualTo(AgentRunStatus.COMPLETED);
        expectTool.set(false);
        var unbound = buildContext(6, 30, List.of(), "TOOL", false);
        assertThat(execute(unbound, null, null).status()).isEqualTo(AgentRunStatus.COMPLETED);
        verifyNoInteractions(retrieval, mcpToolRouter);
        var trace = ArgumentCaptor.forClass(KnowledgeTrace.class);
        verify(traceSink).accept(trace.capture());
        assertThat(trace.getValue().toString()).contains("TOOL", "NOT_CALLED");
    }

    @Test
    void stopsOfferingSearchAtLimitAndKeepsFailedCallsPaired() {
        var attempts = new AtomicInteger();
        useClient((request, handler, token) -> {
            if (attempts.getAndIncrement() == 0) {
                assertThat(request.tools()).extracting(ToolDefinition::name).containsExactly("knowledge_search");
                return response(search("1", "a"), search("2", "b"), search("3", "c"), search("4", "d"));
            }
            assertThat(request.tools()).isEmpty();
            assertThat(request.messages()).hasSize(6);
            assertThat(request.messages().getLast().isToolError()).isTrue();
            return response();
        });
        var result = execute(toolContext(false), null, null);
        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        verify(retrieval, times(3)).searchForAgent(eq(5L), any(), any(), anyInt(), eq(0.3), any());
        var trace = ArgumentCaptor.forClass(KnowledgeTrace.class);
        verify(traceSink, times(5)).accept(trace.capture());
        assertThat(trace.getValue().calls())
                .extracting(KnowledgeTrace.Call::status).containsExactly("EMPTY", "EMPTY", "EMPTY", "LIMIT");
    }

    @Test
    void recoverableSearchErrorIsRecordedOnRunThreadBeforeContinuing() {
        var owner = Thread.currentThread();
        var requests = new AtomicInteger();
        var writes = new AtomicInteger();
        doAnswer(call -> {
            assertThat(Thread.currentThread()).isSameAs(owner);
            writes.incrementAndGet();
            return null;
        }).when(traceSink).accept(any());
        when(retrieval.searchForAgent(eq(5L), any(), any(), anyInt(), eq(0.3), any()))
                .thenThrow(new IllegalStateException("private search detail"));
        useClient((request, handler, token) -> {
            if (requests.incrementAndGet() == 1) return response(search("1", "a"));
            assertThat(writes.get()).isEqualTo(2);
            assertThat(request.messages().getLast().isToolError()).isTrue();
            assertThat(request.messages().getLast().content()).doesNotContain("private search detail");
            return response();
        });

        var result = execute(toolContext(false), null, null);
        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        verify(traceSink).accept(argThat(trace -> trace.status().equals("FAILED")));
    }

    @Test
    void failedTraceWriteStopsTheRunBeforeAnyMoreToolsOrInference() {
        var requests = new AtomicInteger();
        useClient((request, handler, token) -> requests.incrementAndGet() == 1
                ? response(search("1", "a"), new ToolCall("2", "mcp_1__get_order", "{}"))
                : response());
        doAnswer(call -> {
            KnowledgeTrace trace = call.getArgument(0);
            if (!trace.calls().isEmpty()) throw new IllegalStateException("private database detail");
            return null;
        }).when(traceSink).accept(any());
        var events = new ArrayList<AgentEvent>();
        var result = execute(toolContext(true), events::add, null);

        assertThat(result.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(((AgentEvent.RunFailed) events.getLast()).errorCode()).isEqualTo(RunFailureCode.INTERNAL_ERROR);
        assertThat(events + result.errorMessage()).doesNotContain("private database detail");
        assertThat(requests).hasValue(1);
        verify(mcpToolRouter, never()).execute(any(), any(), anyInt(), any());
        verify(recorder).recordResult(result);
    }

    @Test
    void cancellingDuringTraceWriteDropsTheToolMessageAndStopsRemainingCalls() {
        var token = CancellationToken.none();
        useClient((request, handler, ignored) ->
                response(search("1", "a"), new ToolCall("2", "mcp_1__get_order", "{}")));
        doAnswer(call -> {
            KnowledgeTrace trace = call.getArgument(0);
            if (!trace.calls().isEmpty()) token.cancel();
            return null;
        }).when(traceSink).accept(any());

        var events = new ArrayList<AgentEvent>();
        execute(toolContext(true), events::add, token);
        assertThat(((AgentEvent.RunFailed) events.getLast()).errorCode()).isEqualTo(RunFailureCode.CANCELLED);
        verify(recorder, never()).recordMessage(argThat(m -> m.role() == LlmRole.TOOL));
        verify(mcpToolRouter, never()).execute(any(), any(), anyInt(), any());
    }

    @Test
    void cancellationDuringSearchStopsRemainingToolsAndInference() {
        var token = CancellationToken.none();
        var requests = new AtomicInteger();
        useClient((req, handler, ignored) -> {
            requests.incrementAndGet();
            return response(search("1", "a"), new ToolCall("2", "mcp_1__get_order", "{}"));
        });
        when(retrieval.searchForAgent(eq(5L), any(), any(), anyInt(), eq(0.3), any())).thenAnswer(invocation -> {
            token.cancel();
            return List.of();
        });
        var events = new ArrayList<AgentEvent>();
        execute(toolContext(true), events::add, token);
        assertThat(((AgentEvent.RunFailed) events.getLast()).errorCode()).isEqualTo(RunFailureCode.CANCELLED);
        assertThat(requests).hasValue(1);
        verify(mcpToolRouter, never()).execute(any(), any(), anyInt(), any());
    }

    @Test
    void knowledgeRunDoesNotExposeEchoedProviderErrors() {
        useClient((request, handler, token) -> {
            throw new LlmApiException(400, false, "回显查询和分片正文");
        });
        var events = new ArrayList<AgentEvent>();
        var result = execute(toolContext(false), events::add, null);
        assertThat(result.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(events + result.errorMessage()).doesNotContain("回显查询和分片正文");
    }

    private void useClient(ChatAction action) {
        bind(new StubOpenAiClient(action));
    }

    private static LlmResponse response(ToolCall... calls) {
        return new LlmResponse(calls.length == 0 ? "完成" : "", "", List.of(calls),
                calls.length == 0 ? "stop" : "tool_calls", TokenUsage.ZERO);
    }

    private static ToolCall search(String id, String query) {
        return new ToolCall(id, "knowledge_search", "{\"query\":\"" + query + "\"}");
    }

    private Turn toolContext(boolean withMcp) {
        return buildContext(6, 30, List.of(3L), "TOOL", withMcp);
    }

    private Turn buildContext(int maxSteps, int timeoutSeconds) {
        return buildContext(maxSteps, timeoutSeconds, List.of(), "AUTO", true);
    }

    private Turn buildContext(int maxSteps, int timeoutSeconds, List<Long> kbIds, String kbMode, boolean withMcp) {
        return buildContext(maxSteps, timeoutSeconds, kbIds, kbMode, withMcp, false);
    }

    private Turn buildContext(int maxSteps, int timeoutSeconds, List<Long> kbIds, String kbMode,
                                               boolean withMcp, boolean lowEffort) {
        var agent = new AgentRuntimeSpec(5L, "agent", "NATIVE", 1L, "You are helpful.", null, null,
                maxSteps, timeoutSeconds, 8000, 20, true, kbIds, kbMode, 5, 0.3, 6000,
                withMcp ? List.of(new McpBindingSpec(1L, null)) : List.of(), lowEffort, List.of());
        return new Turn(agent, new RunInput(99L, List.of(), "查一下 1001 订单", "查一下 1001 订单", recorder, traceSink));
    }

    private record Turn(AgentRuntimeSpec agent, RunInput input) {
        String rawQuestion() { return input.rawQuestion(); }
        String currentUserPrompt() { return input.currentUserPrompt(); }
    }

    private AgentRunResult execute(Turn turn, AgentEventListener listener, CancellationToken token) {
        when(agents.findRuntimeSpec(turn.agent().id())).thenReturn(java.util.Optional.of(turn.agent()));
        return runner.prepare(turn.agent().id()).execution().execute(turn.input(), listener, token);
    }

    @FunctionalInterface
    private interface ChatAction {
        LlmResponse run(LlmRequest request, LlmStreamHandler handler, CancellationToken token);
    }

    private record StubOpenAiClient(ChatAction action) implements LlmClient {
        @Override
        public LlmProtocol protocol() {
            return LlmProtocol.OPENAI;
        }

        @Override
        public LlmResponse streamChat(LlmRequest request, LlmStreamHandler handler, CancellationToken cancellationToken) {
            return action.run(request, handler, cancellationToken);
        }
    }
}
