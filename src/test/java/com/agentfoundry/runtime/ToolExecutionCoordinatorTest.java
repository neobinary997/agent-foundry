package com.agentfoundry.runtime;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.mcp.McpServerConfig;
import com.agentfoundry.mcp.McpToolDescriptor;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.McpTransportType;
import com.agentfoundry.mcp.ToolExecutionResult;
import com.agentfoundry.mcp.ToolRegistry;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class ToolExecutionCoordinatorTest {

    private final ObjectMapper objectMapper = new ObjectMapper();

    private static McpServerConfig server() {
        return new McpServerConfig(1L, "erp", McpTransportType.STREAMABLE_HTTP,
                "http://localhost:9001/mcp", Map.of(), "", 15);
    }

    @Test
    void executesContiguousReadOnlyToolsInParallelAndPreservesOriginalOrder() {
        var router = mock(McpToolRouter.class);
        var registry = ToolRegistry.builder().registerServerTools(server(), List.of(
                new McpToolDescriptor("read_a", "读A", Map.of(), true),
                new McpToolDescriptor("read_b", "读B", Map.of(), true)
        ), null).build();

        var bothStarted = new CountDownLatch(2);
        var fastResultVisible = new CountDownLatch(1);
        when(router.execute(any(), any(), anyInt(), any())).thenAnswer(inv -> {
            ToolCall call = inv.getArgument(1);
            bothStarted.countDown();
            assertThat(bothStarted.await(3, TimeUnit.SECONDS))
                    .as("Both read-only tools must execute concurrently")
                    .isTrue();
            if ("tc_a".equals(call.id())) {
                assertThat(fastResultVisible.await(3, TimeUnit.SECONDS)).isTrue();
                return new ToolExecutionResult(false, "result-a", 60L, "erp / read_a");
            }
            return new ToolExecutionResult(false, "result-b", 5L, "erp / read_b");
        });

        var coordinator = new ToolExecutionCoordinator(
                new RunTools(registry, router, null, ignored -> {}),
                new ToolLoopGuard(objectMapper)
        );
        List<AgentEvent> events = new ArrayList<>();
        List<String> completedIds = new ArrayList<>();

        var result = coordinator.executeStep(
                99L, 1,
                List.of(
                        new ToolCall("tc_a", "mcp_1__read_a", "{\"id\":1}"),
                        new ToolCall("tc_b", "mcp_1__read_b", "{\"id\":2}")
                ),
                8000,
                event -> {
                    events.add(event);
                    if (event instanceof AgentEvent.ToolCallFinished finished && finished.toolCallId().equals("tc_b")) {
                        fastResultVisible.countDown();
                    }
                },
                CancellationToken.none(),
                completed -> completedIds.add(completed.call().id() + ":" + completed.outcome().result().content())
        );

        assertThat(result.cancelled()).isFalse();
        assertThat(result.executedCount()).isEqualTo(2);
        assertThat(completedIds).containsExactly("tc_a:result-a", "tc_b:result-b");
        assertThat(events).extracting(AgentEvent::eventType).containsExactly(
                "tool_call_started",
                "tool_call_started",
                "tool_call_finished",
                "tool_call_finished"
        );
        assertThat(((AgentEvent.ToolCallFinished) events.get(2)).toolCallId()).isEqualTo("tc_b");
        assertThat(((AgentEvent.ToolCallFinished) events.get(3)).toolCallId()).isEqualTo("tc_a");
    }

    @Test
    void limitsActiveReadOnlyCallsAndPreservesOrderAcrossBatches() throws Exception {
        var router = mock(McpToolRouter.class);
        var registry = ToolRegistry.builder().registerServerTools(server(), List.of(
                new McpToolDescriptor("read_a", "读A", Map.of(), true)
        ), null).build();
        var started = new CountDownLatch(ToolExecutionCoordinator.MAX_PARALLEL_CALLS);
        var release = new CountDownLatch(1);
        var active = new AtomicInteger();
        var peak = new AtomicInteger();
        when(router.execute(any(), any(), anyInt(), any())).thenAnswer(inv -> {
            peak.accumulateAndGet(active.incrementAndGet(), Math::max);
            started.countDown();
            try {
                assertThat(release.await(3, TimeUnit.SECONDS)).isTrue();
                return new ToolExecutionResult(false, "ok", 1, "erp");
            } finally {
                active.decrementAndGet();
            }
        });
        var coordinator = new ToolExecutionCoordinator(new RunTools(registry, router, null, ignored -> {}),
                new ToolLoopGuard(objectMapper));
        var calls = java.util.stream.IntStream.range(0, 12)
                .mapToObj(i -> new ToolCall("tc_" + i, "mcp_1__read_a", "{\"id\":" + i + "}")).toList();
        var completed = new ArrayList<ToolCall>();
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            var result = pool.submit(() -> coordinator.executeStep(99, 1, calls, 8000, AgentEventListener.NOOP,
                    CancellationToken.none(), item -> completed.add(item.call())));
            try {
                assertThat(started.await(2, TimeUnit.SECONDS)).isTrue();
            } finally {
                release.countDown();
            }
            assertThat(result.get(3, TimeUnit.SECONDS).executedCount()).isEqualTo(12);
        }
        assertThat(peak.get()).isEqualTo(ToolExecutionCoordinator.MAX_PARALLEL_CALLS);
        assertThat(completed).isEqualTo(calls);
    }

    @Test
    void keepsUnannotatedOrWriteToolsStrictlySerial() {
        var router = mock(McpToolRouter.class);
        var registry = ToolRegistry.builder().registerServerTools(server(), List.of(
                new McpToolDescriptor("write_a", "写A", Map.of(), false),
                new McpToolDescriptor("write_b", "写B", Map.of(), null)
        ), null).build();

        var active = new AtomicInteger();
        var maxConcurrent = new AtomicInteger();
        when(router.execute(any(), any(), anyInt(), any())).thenAnswer(inv -> {
            int now = active.incrementAndGet();
            maxConcurrent.accumulateAndGet(now, Math::max);
            try {
                Thread.sleep(30L);
                ToolCall call = inv.getArgument(1);
                return new ToolExecutionResult(false, "done-" + call.id(), 30L, call.name());
            } finally {
                active.decrementAndGet();
            }
        });

        var coordinator = new ToolExecutionCoordinator(
                new RunTools(registry, router, null, ignored -> {}),
                new ToolLoopGuard(objectMapper)
        );
        List<AgentEvent> events = new ArrayList<>();
        var result = coordinator.executeStep(
                99L, 1,
                List.of(
                        new ToolCall("tc_1", "mcp_1__write_a", "{}"),
                        new ToolCall("tc_2", "mcp_1__write_b", "{}")
                ),
                8000,
                events::add,
                CancellationToken.none(),
                ignored -> {}
        );

        assertThat(result.cancelled()).isFalse();
        assertThat(result.executedCount()).isEqualTo(2);
        assertThat(maxConcurrent.get()).isEqualTo(1);
        assertThat(events).extracting(AgentEvent::eventType).containsExactly(
                "tool_call_started",
                "tool_call_finished",
                "tool_call_started",
                "tool_call_finished"
        );
    }

    @Test
    void parallelBatchHonorsLoopGuardForDuplicateCallsWithinSameStep() {
        var router = mock(McpToolRouter.class);
        var registry = ToolRegistry.builder().registerServerTools(server(), List.of(
                new McpToolDescriptor("read_a", "读A", Map.of(), true)
        ), null).build();
        when(router.execute(any(), any(), anyInt(), any()))
                .thenReturn(new ToolExecutionResult(false, "ok", 5L, "erp / read_a"));

        var coordinator = new ToolExecutionCoordinator(
                new RunTools(registry, router, null, ignored -> {}),
                new ToolLoopGuard(objectMapper)
        );
        List<ToolExecutionCoordinator.CompletedCall> completed = new ArrayList<>();
        var result = coordinator.executeStep(
                99L, 1,
                List.of(
                        new ToolCall("tc_1", "mcp_1__read_a", "{\"id\":1}"),
                        new ToolCall("tc_2", "mcp_1__read_a", "{\"id\":1}"),
                        new ToolCall("tc_3", "mcp_1__read_a", "{\"id\":1}")
                ),
                8000,
                AgentEventListener.NOOP,
                CancellationToken.none(),
                completed::add
        );

        assertThat(result.cancelled()).isFalse();
        assertThat(result.executedCount()).isEqualTo(2);
        verify(router, times(2)).execute(any(), any(), anyInt(), any());
        assertThat(completed).hasSize(3);
        assertThat(completed.get(2).executed()).isFalse();
        assertThat(completed.get(2).outcome().result().isError()).isTrue();
        assertThat(completed.get(2).outcome().result().content()).contains("重复调用");
    }

    @Test
    void cancellationDuringParallelBatchDropsUnfinishedResults() {
        var router = mock(McpToolRouter.class);
        var registry = ToolRegistry.builder().registerServerTools(server(), List.of(
                new McpToolDescriptor("read_a", "读A", Map.of(), true),
                new McpToolDescriptor("read_b", "读B", Map.of(), true)
        ), null).build();
        var token = new CancellationToken();
        when(router.execute(any(), any(), anyInt(), any())).thenAnswer(inv -> {
            token.cancel();
            return new ToolExecutionResult(true, "工具调用已取消", 1L, "erp");
        });

        var coordinator = new ToolExecutionCoordinator(
                new RunTools(registry, router, null, ignored -> {}),
                new ToolLoopGuard(objectMapper)
        );
        List<AgentEvent> events = new ArrayList<>();
        List<ToolExecutionCoordinator.CompletedCall> completed = new ArrayList<>();

        var result = coordinator.executeStep(
                99L, 1,
                List.of(
                        new ToolCall("tc_1", "mcp_1__read_a", "{}"),
                        new ToolCall("tc_2", "mcp_1__read_b", "{}")
                ),
                8000,
                events::add,
                token,
                completed::add
        );

        assertThat(result.cancelled()).isTrue();
        assertThat(result.executedCount()).isZero();
        assertThat(completed).isEmpty();
        assertThat(events).noneMatch(AgentEvent.ToolCallFinished.class::isInstance);
    }
}
