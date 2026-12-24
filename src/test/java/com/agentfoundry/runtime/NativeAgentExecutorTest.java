package com.agentfoundry.runtime;

import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.gateway.CancellationToken;
import com.agentfoundry.gateway.LlmApiException;
import com.agentfoundry.gateway.LlmClient;
import com.agentfoundry.gateway.LlmClientRegistry;
import com.agentfoundry.gateway.LlmProtocol;
import com.agentfoundry.gateway.LlmRequest;
import com.agentfoundry.gateway.LlmResponse;
import com.agentfoundry.gateway.LlmStreamHandler;
import com.agentfoundry.gateway.TokenUsage;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.knowledge.retrieval.KnowledgeHit;
import com.agentfoundry.knowledge.retrieval.KnowledgeRetrievalService;
import com.agentfoundry.mcp.McpServerConfig;
import com.agentfoundry.mcp.McpToolDescriptor;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.McpTransportType;
import com.agentfoundry.mcp.ToolExecutionResult;
import com.agentfoundry.mcp.ToolRegistry;
import com.agentfoundry.persistence.entity.AgentEntity;
import com.agentfoundry.persistence.entity.ChatMessageEntity;
import com.agentfoundry.persistence.entity.LlmModelEntity;
import com.agentfoundry.persistence.entity.LlmProviderEntity;
import com.agentfoundry.persistence.mapper.AgentRunMapper;
import com.agentfoundry.persistence.mapper.ChatMessageMapper;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import tools.jackson.databind.ObjectMapper;

import java.security.SecureRandom;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.atLeastOnce;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class NativeAgentExecutorTest {

    @Mock
    private McpToolRouter mcpToolRouter;
    @Mock
    private ChatMessageMapper chatMessageMapper;
    @Mock
    private AgentRunMapper agentRunMapper;

    @Mock
    private KnowledgeRetrievalService retrieval;

    private KnowledgeContext knowledgeContext() {
        return new KnowledgeContext(retrieval, agentRunMapper, new ObjectMapper());
    }

    private CryptoService cryptoService;
    private NativeAgentExecutor executor;
    private LlmProviderEntity provider;
    private LlmModelEntity model;

    @BeforeEach
    void setUp() {
        byte[] key = new byte[32];
        new SecureRandom().nextBytes(key);
        cryptoService = new CryptoService(Base64.getEncoder().encodeToString(key));

        provider = new LlmProviderEntity();
        provider.setId(1L);
        provider.setProtocol("OPENAI");
        provider.setBaseUrl("https://api.example.com");
        provider.setApiKeyEncrypted(cryptoService.encrypt("sk-test-1234"));
        provider.setTimeoutSeconds(30);
        provider.setEnabled(true);

        model = new LlmModelEntity();
        model.setId(10L);
        model.setProviderId(1L);
        model.setModelCode("gpt-4.1");
        model.setSupportTools(true);
        model.setEnabled(true);
    }

    @AfterEach
    void tearDown() {
        if (executor != null) {
            executor.destroy();
        }
    }

    @Test
    void multiStepToolCallLoopCompletesAndPersistsMetrics() {
        AtomicInteger callIndex = new AtomicInteger(0);
        LlmClient stubClient = new StubOpenAiClient((req, handler, token) -> {
            assertThat(req.messages().getFirst().content()).contains("参考正文", "查一下 1001 订单");
            assertThat(req.systemPrompt()).doesNotContain("参考正文");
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

        executor = new NativeAgentExecutor(
                new LlmClientRegistry(List.of(stubClient)),
                mcpToolRouter,
                cryptoService,
                chatMessageMapper,
                agentRunMapper,
                new ObjectMapper(), knowledgeContext()
        );

        when(mcpToolRouter.execute(any(), any(), anyInt(), any()))
                .thenReturn(new ToolExecutionResult(false, "{\"status\":\"signed\"}", 18L, "erp / get_order"));

        List<AgentEvent> events = new ArrayList<>();
        var ctx = buildContext(5, 30);
        ctx.agent().setKnowledgeBaseIds(new Long[]{3L});
        var token = CancellationToken.none();
        when(retrieval.search(List.of(3L), ctx.rawQuestion(), 5, 0.3, 6000, token))
                .thenReturn(List.of(new KnowledgeHit(3, "手册", 7, "订单", 9, 0, "第 1 页", "参考正文", 0.94)));
        AgentRunResult result = executor.execute(ctx, events::add, token);
        verify(retrieval).search(List.of(3L), ctx.rawQuestion(), 5, 0.3, 6000, token);
        verify(agentRunMapper).updateKnowledge(eq(99L), org.mockito.ArgumentMatchers.argThat(json ->
                json.contains("HIT") && json.contains("0.94") && !json.contains("参考正文")));
        assertThat(ctx.currentUserPrompt()).doesNotContain("参考正文");

        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(result.stepsCount()).isEqualTo(2);
        assertThat(result.toolCallsCount()).isEqualTo(1);
        assertThat(result.promptTokens()).isEqualTo(250);
        assertThat(result.completionTokens()).isEqualTo(50);
        assertThat(result.finalText()).isEqualTo("订单 1001 已签收。");
        assertThat(events).extracting(AgentEvent::eventType).containsExactly(
                "step_started",
                "reasoning_delta",
                "tool_call_started",
                "tool_call_finished",
                "step_started",
                "text_delta",
                "run_completed"
        );
        verify(chatMessageMapper, atLeastOnce()).insert(any(ChatMessageEntity.class));
        verify(agentRunMapper).updateFinished(
                eq(99L), eq("COMPLETED"), eq(2), eq(1), eq(250), eq(50), eq(null), any(), any()
        );
    }

    @Test
    void maxStepsExceededTriggersCircuitBreaker() {
        LlmClient infiniteToolClient = new StubOpenAiClient((req, handler, token) -> new LlmResponse(
                "",
                "",
                List.of(new ToolCall("tc_loop", "mcp_1__get_order", "{}")),
                "tool_calls",
                new TokenUsage(50, 10)
        ));

        executor = new NativeAgentExecutor(
                new LlmClientRegistry(List.of(infiniteToolClient)),
                mcpToolRouter,
                cryptoService,
                chatMessageMapper,
                agentRunMapper,
                new ObjectMapper(), knowledgeContext()
        );

        when(mcpToolRouter.execute(any(), any(), anyInt(), any()))
                .thenReturn(new ToolExecutionResult(false, "ok", 5L, "erp / get_order"));

        List<AgentEvent> events = new ArrayList<>();
        AgentRunResult result = executor.execute(buildContext(2, 30), events::add, CancellationToken.none());

        assertThat(result.status()).isEqualTo(AgentRunStatus.MAX_STEPS_EXCEEDED);
        assertThat(result.stepsCount()).isEqualTo(2);
        assertThat(result.toolCallsCount()).isEqualTo(2);
        assertThat(events.getLast()).isInstanceOf(AgentEvent.RunFailed.class);
        assertThat(((AgentEvent.RunFailed) events.getLast()).errorCode()).isEqualTo("MAX_STEPS_EXCEEDED");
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

        executor = new NativeAgentExecutor(
                new LlmClientRegistry(List.of(flakyClient)),
                mcpToolRouter,
                cryptoService,
                chatMessageMapper,
                agentRunMapper,
                new ObjectMapper(), knowledgeContext()
        );

        var ctx = buildContext(3, 30);
        ctx.agent().setKnowledgeBaseIds(new Long[]{9L});
        var token = CancellationToken.none();
        AgentRunResult recovered = executor.execute(ctx, AgentEventListener.NOOP, token);
        verify(retrieval).search(List.of(9L), ctx.rawQuestion(), 5, 0.3, 6000, token);
        assertThat(recovered.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(attempts.get()).isEqualTo(2);

        CancellationToken cancelled = new CancellationToken();
        cancelled.cancel();
        List<AgentEvent> cancelEvents = new ArrayList<>();
        AgentRunResult stopped = executor.execute(buildContext(3, 30), cancelEvents::add, cancelled);
        assertThat(stopped.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(((AgentEvent.RunFailed) cancelEvents.getLast()).errorCode()).isEqualTo("CANCELLED");
    }

    @Test
    void retrievalFailureOrCancellationStopsBeforeChat() {
        LlmClient client = new StubOpenAiClient((req, handler, token) -> {
            throw new AssertionError("检索失败或取消后不应调用对话模型");
        });
        executor = new NativeAgentExecutor(new LlmClientRegistry(List.of(client)), mcpToolRouter,
                cryptoService, chatMessageMapper, agentRunMapper, new ObjectMapper(), knowledgeContext());
        var ctx = buildContext(3, 30);
        ctx.agent().setKnowledgeBaseIds(new Long[]{9L});
        for (boolean cancel : List.of(false, true)) {
            CancellationToken token = CancellationToken.none();
            when(retrieval.search(List.of(9L), ctx.rawQuestion(), 5, 0.3, 6000, token)).thenAnswer(call -> {
                if (cancel) token.cancel();
                throw new IllegalStateException("private");
            });
            var events = new ArrayList<AgentEvent>();
            var result = executor.execute(ctx, events::add, token);
            assertThat(result.status()).isEqualTo(AgentRunStatus.FAILED);
            assertThat(events.toString()).doesNotContain("private");
            assertThat(((AgentEvent.RunFailed) events.getLast()).errorCode())
                    .isEqualTo(cancel ? "CANCELLED" : "KNOWLEDGE_ERROR");
        }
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
        executor = new NativeAgentExecutor(new LlmClientRegistry(List.of(client)), mcpToolRouter,
                cryptoService, chatMessageMapper, agentRunMapper, new ObjectMapper(), knowledgeContext());
        when(mcpToolRouter.execute(any(), any(), anyInt(), any()))
                .thenReturn(new ToolExecutionResult(false, "ok", 1L, "订单"));
        List<AgentEvent> events = new ArrayList<>();
        AgentRunResult result = executor.execute(buildContext(5, 30), events::add, CancellationToken.none());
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
        executor = new NativeAgentExecutor(new LlmClientRegistry(List.of(client)), mcpToolRouter,
                cryptoService, chatMessageMapper, agentRunMapper, new ObjectMapper(), knowledgeContext());
        when(mcpToolRouter.execute(any(), any(), anyInt(), any())).thenAnswer(invocation -> {
            cancellation.cancel();
            return new ToolExecutionResult(false, "ok", 1L, "订单");
        });
        List<AgentEvent> events = new ArrayList<>();
        AgentRunResult result = executor.execute(buildContext(5, 30), events::add, cancellation);
        assertThat(result.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(requests.get()).isEqualTo(1);
        verify(mcpToolRouter).execute(any(), any(), anyInt(), any());
        assertThat(((AgentEvent.RunFailed) events.getLast()).errorCode()).isEqualTo("CANCELLED");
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
        executor = new NativeAgentExecutor(new LlmClientRegistry(List.of(client)), mcpToolRouter,
                cryptoService, chatMessageMapper, agentRunMapper, new ObjectMapper(), knowledgeContext());
        List<AgentEvent> events = new ArrayList<>();
        AgentRunResult result = executor.execute(buildContext(5, 1), events::add, CancellationToken.none());
        assertThat(result.status()).isEqualTo(AgentRunStatus.TIMEOUT);
        assertThat(((AgentEvent.RunFailed) events.getLast()).errorCode()).isEqualTo("TIMEOUT");
        verify(agentRunMapper).updateFinished(eq(99L), eq("TIMEOUT"), eq(1), eq(0), eq(0), eq(0),
                any(), any(), any());
    }

    private AgentExecutionContext buildContext(int maxSteps, int timeoutSeconds) {
        AgentEntity agent = new AgentEntity();
        agent.setId(5L);
        agent.setName("OpsAgent");
        agent.setRuntimeType("NATIVE");
        agent.setModelId(10L);
        agent.setSystemPrompt("You are helpful.");
        agent.setMaxSteps(maxSteps);
        agent.setRunTimeoutSeconds(timeoutSeconds);
        agent.setToolResultMaxChars(8000);
        agent.setHistoryWindowSize(20);
        agent.setEnabled(true);

        McpServerConfig server = new McpServerConfig(1L, "erp", McpTransportType.STREAMABLE_HTTP,
                "http://localhost:9000/mcp", Map.of(), "", 15);
        ToolRegistry registry = ToolRegistry.builder()
                .registerServerTools(server, List.of(new McpToolDescriptor("get_order", "查询订单", Map.of())), null)
                .build();

        return new AgentExecutionContext(
                99L,
                88L,
                "PLAYGROUND:5:test",
                agent,
                model,
                provider,
                List.of(),
                "查一下 1001 订单",
                "查一下 1001 订单",
                registry,
                LocalDateTime.now(ZoneOffset.UTC)
        );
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
