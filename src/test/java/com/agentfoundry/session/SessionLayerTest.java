package com.agentfoundry.session;

import com.agentfoundry.common.concurrent.InMemoryKeyedSerialExecutor;
import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.session.ChatMessageMapper.HistoryRow;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.time.Duration;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

class SessionLayerTest {

    @Test
    void historyReplaysDialogueChronologicallyWithGroupSendersAndNoEmptyReplies() {
        var messages = mock(ChatMessageMapper.class);
        var loader = new SessionContextLoader(messages, new ObjectMapper());
        when(messages.findRecentTurns(1L, 3, null)).thenReturn(List.of(
                new HistoryRow(1L, "USER", "张三", "查订单", null, null, null, false),
                new HistoryRow(1L, "ASSISTANT", null, "已发货", null, null, null, false),
                new HistoryRow(2L, "USER", "李四", "查物流", null, null, null, false),
                new HistoryRow(3L, "USER", null, "再试", null, null, null, false),
                new HistoryRow(3L, "ASSISTANT", null, "  ", null, null, null, false)));

        assertThat(loader.loadHistory(1L, 3, ChatType.GROUP, null)).containsExactly(
                LlmMessage.user("[张三]: 查订单"), LlmMessage.assistant("已发货", null, List.of()),
                LlmMessage.user("[李四]: 查物流"), LlmMessage.user("[群成员]: 再试"));
    }

    @Test
    void historyPairsParallelCallsWithinEachStepAndSkipsSensitiveAndBrokenRecords() {
        var messages = mock(ChatMessageMapper.class);
        var json = new ObjectMapper();
        var loader = new SessionContextLoader(messages, json);
        var first = new ToolCall("a", "mcp_1__order", "{\"id\":1001}");
        var second = new ToolCall("b", "mcp_2__ship", "{}");
        var search = new ToolCall("s", "knowledge_search", "{}");
        var missing = new ToolCall("lost", "mcp_1__order", "{}");
        var invalid = new ToolCall("bad", "mcp_1__order", "{");
        when(messages.findRecentTurns(1L, 2, null)).thenReturn(List.of(
                new HistoryRow(1L, "USER", null, "查订单", null, null, null, false),
                new HistoryRow(1L, "ASSISTANT", null, "处理中",
                        json.writeValueAsString(List.of(first, search, second, missing, invalid)), null, null, false),
                new HistoryRow(1L, "TOOL", null, "超时", null, "b", second.name(), true),
                new HistoryRow(1L, "TOOL", null, "检索摘要", null, "s", search.name(), false),
                new HistoryRow(1L, "TOOL", null, "运单号", null, "a", first.name(), false),
                new HistoryRow(1L, "TOOL", null, "损坏参数", null, "bad", invalid.name(), false),
                new HistoryRow(1L, "ASSISTANT", null, null, json.writeValueAsString(List.of(new ToolCall("a", first.name(), ""))), null, null, false),
                new HistoryRow(1L, "TOOL", null, "新状态", null, "a", first.name(), false),
                new HistoryRow(1L, "ASSISTANT", null, null, "{", null, null, false),
                new HistoryRow(1L, "TOOL", null, "损坏", null, "a", first.name(), false),
                new HistoryRow(1L, "ASSISTANT", null, null, json.writeValueAsString(List.of(missing)), null, null, false),
                new HistoryRow(2L, "USER", null, "继续", null, null, null, false),
                new HistoryRow(2L, "TOOL", null, "孤立结果", null, "lost", missing.name(), false)));

        assertThat(loader.loadHistory(1L, 2, ChatType.DM, null)).containsExactly(
                LlmMessage.user("查订单"), LlmMessage.assistant(null, null, List.of(first, second)),
                LlmMessage.toolResult("a", first.name(), "运单号", false),
                LlmMessage.toolResult("b", second.name(), "超时", true),
                LlmMessage.assistant(null, null, List.of(new ToolCall("a", first.name(), "{}"))),
                LlmMessage.toolResult("a", first.name(), "新状态", false), LlmMessage.user("继续"));
    }

    @Test
    void serialExecutorEnforcesFifoPerSessionConcurrencyAcrossSessionsAndQueueLimit() throws Exception {
        InMemoryKeyedSerialExecutor executor = new InMemoryKeyedSerialExecutor(3, Duration.ofMillis(10), false);
        try {
            // 1. Strict FIFO serial execution within the same sessionKey
            List<Integer> order = new CopyOnWriteArrayList<>();
            AtomicInteger concurrentInsideSameSession = new AtomicInteger(0);
            AtomicInteger maxObservedConcurrency = new AtomicInteger(0);
            CountDownLatch serialDone = new CountDownLatch(3);

            for (int i = 1; i <= 3; i++) {
                final int seq = i;
                boolean accepted = executor.submit("PLAYGROUND:1:serial", () -> {
                    int current = concurrentInsideSameSession.incrementAndGet();
                    maxObservedConcurrency.accumulateAndGet(current, Math::max);
                    try {
                        Thread.sleep(25);
                        order.add(seq);
                    } catch (InterruptedException ignored) {
                        Thread.currentThread().interrupt();
                    } finally {
                        concurrentInsideSameSession.decrementAndGet();
                        serialDone.countDown();
                    }
                });
                assertThat(accepted).isTrue();
            }

            assertThat(serialDone.await(5, TimeUnit.SECONDS)).isTrue();
            assertThat(order).containsExactly(1, 2, 3);
            assertThat(maxObservedConcurrency.get()).isEqualTo(1);

            // 2. Bounded queue rejection when same session is blocked
            CountDownLatch blockGate = new CountDownLatch(1);
            CountDownLatch runningEntered = new CountDownLatch(1);
            assertThat(executor.submit("PLAYGROUND:1:full", () -> {
                runningEntered.countDown();
                try {
                    blockGate.await(5, TimeUnit.SECONDS);
                } catch (InterruptedException ignored) {
                    Thread.currentThread().interrupt();
                }
            })).isTrue();
            assertThat(runningEntered.await(2, TimeUnit.SECONDS)).isTrue();

            // Queue capacity is 3 -> 3 queued items accepted, 4th rejected
            assertThat(executor.submit("PLAYGROUND:1:full", () -> {})).isTrue();
            assertThat(executor.submit("PLAYGROUND:1:full", () -> {})).isTrue();
            assertThat(executor.submit("PLAYGROUND:1:full", () -> {})).isTrue();
            assertThat(executor.submit("PLAYGROUND:1:full", () -> {})).isFalse();

            // 3. Different sessionKey executes concurrently while previous session is blocked
            CountDownLatch otherSessionDone = new CountDownLatch(1);
            assertThat(executor.submit("PLAYGROUND:1:other", otherSessionDone::countDown)).isTrue();
            assertThat(otherSessionDone.await(2, TimeUnit.SECONDS)).isTrue();

            blockGate.countDown();
            Thread.sleep(50);

            // 4. Idle eviction cleans up actors after TTL
            int evicted = executor.evictIdleActors();
            assertThat(evicted).isGreaterThanOrEqualTo(2);
        } finally {
            executor.close();
        }
    }
}
