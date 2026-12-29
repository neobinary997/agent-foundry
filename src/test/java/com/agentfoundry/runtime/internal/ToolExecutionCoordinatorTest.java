package com.agentfoundry.runtime.internal;

import com.agentfoundry.runtime.api.AgentEvent;
import com.agentfoundry.runtime.api.AgentEventListener;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.Tool;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.runtime.api.ToolDefinition;
import com.agentfoundry.runtime.api.ToolResult;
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

    private static RunTools boundTools(Tool executor, boolean readOnly, String... names) {
        return new RunTools(java.util.Arrays.stream(names).<Tool>map(name -> new Tool() {
            @Override public ToolDefinition definition() { return new ToolDefinition("mcp_1__" + name, name, Map.of()); }
            @Override public boolean parallelReadOnly() { return readOnly; }
            @Override public ToolResult execute(ToolCall call, int limit, CancellationToken token) {
                return executor.execute(call, limit, token);
            }
        }).toList());
    }

    @Test
    void executesContiguousReadOnlyToolsInParallelAndPreservesOriginalOrder() {
        var router = mock(Tool.class);
        var tools = boundTools(router, true, "read_a", "read_b");

        var bothStarted = new CountDownLatch(2);
        var fastResultVisible = new CountDownLatch(1);
        when(router.execute(any(), anyInt(), any())).thenAnswer(inv -> {
            ToolCall call = inv.getArgument(0);
            bothStarted.countDown();
            assertThat(bothStarted.await(3, TimeUnit.SECONDS))
                    .as("Both read-only tools must execute concurrently")
                    .isTrue();
            if ("tc_a".equals(call.id())) {
                assertThat(fastResultVisible.await(3, TimeUnit.SECONDS)).isTrue();
                return new ToolResult(false, "result-a", 60L);
            }
            return new ToolResult(false, "result-b", 5L);
        });

        var coordinator = new ToolExecutionCoordinator(
                tools,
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
                completed -> completedIds.add(completed.call().id() + ":" + completed.outcome().content())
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
        var router = mock(Tool.class);
        var tools = boundTools(router, true, "read_a");
        var started = new CountDownLatch(ToolExecutionCoordinator.MAX_PARALLEL_CALLS);
        var release = new CountDownLatch(1);
        var active = new AtomicInteger();
        var peak = new AtomicInteger();
        when(router.execute(any(), anyInt(), any())).thenAnswer(inv -> {
            peak.accumulateAndGet(active.incrementAndGet(), Math::max);
            started.countDown();
            try {
                assertThat(release.await(3, TimeUnit.SECONDS)).isTrue();
                return new ToolResult(false, "ok", 1);
            } finally {
                active.decrementAndGet();
            }
        });
        var coordinator = new ToolExecutionCoordinator(tools,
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
        var router = mock(Tool.class);
        var tools = boundTools(router, false, "write_a", "write_b");

        var active = new AtomicInteger();
        var maxConcurrent = new AtomicInteger();
        when(router.execute(any(), anyInt(), any())).thenAnswer(inv -> {
            int now = active.incrementAndGet();
            maxConcurrent.accumulateAndGet(now, Math::max);
            try {
                Thread.sleep(30L);
                ToolCall call = inv.getArgument(0);
                return new ToolResult(false, "done-" + call.id(), 30L);
            } finally {
                active.decrementAndGet();
            }
        });

        var coordinator = new ToolExecutionCoordinator(
                tools,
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
        var router = mock(Tool.class);
        var tools = boundTools(router, true, "read_a");
        when(router.execute(any(), anyInt(), any()))
                .thenReturn(new ToolResult(false, "ok", 5L));

        var coordinator = new ToolExecutionCoordinator(
                tools,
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
        verify(router, times(2)).execute(any(), anyInt(), any());
        assertThat(completed).hasSize(3);
        assertThat(completed.get(2).executed()).isFalse();
        assertThat(completed.get(2).outcome().isError()).isTrue();
        assertThat(completed.get(2).outcome().content()).contains("重复调用");
    }

    @Test
    void cancellationDuringParallelBatchDropsUnfinishedResults() {
        var router = mock(Tool.class);
        var tools = boundTools(router, true, "read_a", "read_b");
        var token = new CancellationToken();
        when(router.execute(any(), anyInt(), any())).thenAnswer(inv -> {
            token.cancel();
            return new ToolResult(true, "工具调用已取消", 1L);
        });

        var coordinator = new ToolExecutionCoordinator(
                tools,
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
