package com.agentfoundry.session;

import com.agentfoundry.common.concurrent.InMemoryKeyedSerialExecutor;
import com.agentfoundry.runtime.api.LlmMessage;
import org.junit.jupiter.api.Test;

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
        var loader = new SessionContextLoader(messages);
        when(messages.findRecentTurns(1L, 3, null)).thenReturn(List.of(
                new ChatMessageMapper.HistoryTurn(null, "再试", "  "),
                new ChatMessageMapper.HistoryTurn("李四", "查物流", null),
                new ChatMessageMapper.HistoryTurn("张三", "查订单", "已发货")));

        assertThat(loader.loadHistory(1L, 3, ChatType.GROUP, null)).containsExactly(
                LlmMessage.user("[张三]: 查订单"), LlmMessage.assistant("已发货", null, List.of()),
                LlmMessage.user("[李四]: 查物流"), LlmMessage.user("[群成员]: 再试"));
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
