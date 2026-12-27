package com.agentfoundry.session;

import com.agentfoundry.common.concurrent.InMemoryKeyedSerialExecutor;
import com.agentfoundry.gateway.LlmMessage;
import com.agentfoundry.gateway.LlmRole;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.persistence.entity.ChatMessageEntity;
import com.agentfoundry.persistence.mapper.ChatMessageMapper;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;

class SessionLayerTest {

    private final ObjectMapper objectMapper = new ObjectMapper();

    @Test
    void contextLoaderRepairsLeadingOrphansDanglingToolCallsAndFormatsGroupSenders() {
        SessionContextLoader loader = new SessionContextLoader(mock(ChatMessageMapper.class), objectMapper);

        ChatMessageEntity orphanTool = msg("TOOL", null, "stale tool result", null, "call_0", "old_tool", false);
        ChatMessageEntity orphanAssistant = msg("ASSISTANT", null, "stale assistant", null, null, null, false);
        ChatMessageEntity user1 = msg("USER", "张三", "查订单 1001", null, null, null, false);
        String validCallsJson = objectMapper.writeValueAsString(List.of(new ToolCall("call_1", "mcp_1__order", "{}")));
        ChatMessageEntity asstWithTool = msg("ASSISTANT", null, "", validCallsJson, null, null, false);
        ChatMessageEntity tool1 = msg("TOOL", null, "订单正常", null, "call_1", "mcp_1__order", false);
        ChatMessageEntity asstFinal = msg("ASSISTANT", null, "订单 1001 正常", null, null, null, false);
        // Dangling tool call from a previously interrupted run (no matching TOOL row)
        ChatMessageEntity user2 = msg("USER", "李四", "再查一下物流", null, null, null, false);
        String danglingCallsJson = objectMapper.writeValueAsString(List.of(new ToolCall("call_2", "mcp_1__ship", "{}")));
        ChatMessageEntity danglingAsst = msg("ASSISTANT", null, "", danglingCallsJson, null, null, false);

        List<LlmMessage> repaired = loader.repairAndConvert(
                List.of(orphanTool, orphanAssistant, user1, asstWithTool, tool1, asstFinal, user2, danglingAsst),
                ChatType.GROUP
        );

        assertThat(repaired).hasSize(5);
        assertThat(repaired.get(0).role()).isEqualTo(LlmRole.USER);
        assertThat(repaired.get(0).content()).isEqualTo("[张三]: 查订单 1001");
        assertThat(repaired.get(1).role()).isEqualTo(LlmRole.ASSISTANT);
        assertThat(repaired.get(1).toolCalls()).hasSize(1);
        assertThat(repaired.get(2).role()).isEqualTo(LlmRole.TOOL);
        assertThat(repaired.get(2).toolCallId()).isEqualTo("call_1");
        assertThat(repaired.get(3).role()).isEqualTo(LlmRole.ASSISTANT);
        assertThat(repaired.get(3).content()).isEqualTo("订单 1001 正常");
        assertThat(repaired.get(4).role()).isEqualTo(LlmRole.USER);
        assertThat(repaired.get(4).content()).isEqualTo("[李四]: 再查一下物流");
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

    private static ChatMessageEntity msg(
            String role,
            String senderName,
            String content,
            String toolCallsJson,
            String toolCallId,
            String toolName,
            boolean isToolError
    ) {
        ChatMessageEntity e = new ChatMessageEntity();
        e.setRole(role);
        e.setSenderName(senderName);
        e.setContent(content);
        e.setToolCallsJson(toolCallsJson);
        e.setToolCallId(toolCallId);
        e.setToolName(toolName);
        e.setIsToolError(isToolError);
        return e;
    }
}
