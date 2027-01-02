package com.agentfoundry.runtime;

import com.agentfoundry.runtime.api.AgentEvent;
import com.agentfoundry.runtime.api.AgentRunStatus;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.LlmResponse;
import com.agentfoundry.runtime.api.ModelException;
import com.agentfoundry.runtime.api.RunContext;
import com.agentfoundry.runtime.api.RunOptions;
import com.agentfoundry.runtime.api.RunRecorder;
import com.agentfoundry.runtime.api.Tool;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.runtime.api.ToolDefinition;
import com.agentfoundry.runtime.api.ToolResult;
import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class AgentRuntimeTest {
    private static final ToolCall CALL = new ToolCall("1", "lookup", "{\"key\":\"private-key\"}");

    private abstract static class Lookup implements Tool {
        @Override public ToolDefinition definition() { return new ToolDefinition("lookup", "lookup", Map.of()); }
    }

    @Test
    void acceptsBoundModelAndToolsWithoutApplicationServices() {
        var history = new ArrayList<LlmMessage>();
        var events = new ArrayList<AgentEvent>();
        var tool = new Lookup() {
            @Override public boolean sensitive() { return true; }
            @Override public ToolResult execute(ToolCall call, int limit, CancellationToken token) {
                assertThat(call).isEqualTo(CALL);
                return new ToolResult(false, "private-data", 1, "saved", "shown");
            }
        };
        var recorder = new RunRecorder() {
            @Override public void recordMessage(LlmMessage message) { history.add(message); }
        };
        var runtime = new AgentRuntime((request, stream, token) -> {
            assertThat(request.systemPrompt()).isEqualTo("system");
            assertThat(request.tools()).containsExactly(tool.definition());
            if (request.messages().size() == 1) return call();
            assertThat(request.messages().getLast().content()).isEqualTo("private-data");
            return answer();
        });
        var context = new RunContext(42, "system", List.of(), "question", List.of(tool), RunOptions.DEFAULT, recorder);
        var result = runtime.execute(context, events::add, null);
        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(result.stepsCount()).isEqualTo(2);
        assertThat(history.get(1).content()).isEqualTo("saved");
        assertThat(events.toString()).contains("shown");
        assertThat(history.toString() + events).doesNotContain("private-data", "private-key");
    }

    @Test
    void toolTimeoutCancelsOnlyTheCallAndTheModelCanStillAnswer() {
        verifyToolTimeout(false);
    }

    @Test
    void parallelTimeoutCancelsOnlyTheSlowCallAndPreservesTheSiblingResult() {
        verifyToolTimeout(true);
    }

    private void verifyToolTimeout(boolean parallel) {
        var parent = new CancellationToken();
        var cancelled = new CountDownLatch(1);
        var sibling = new ToolCall("2", "lookup", "{\"key\":\"other\"}");
        var tool = new Lookup() {
            @Override public boolean parallelReadOnly() { return parallel; }
            @Override public int timeoutSeconds() { return 1; }
            @Override public ToolResult execute(ToolCall call, int limit, CancellationToken token) {
                if (call.equals(sibling)) return new ToolResult(false, "ready", 1);
                token.onCancel(cancelled::countDown);
                try {
                    cancelled.await();
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                }
                return new ToolResult(false, "late", 1000);
            }
        };
        var runtime = new AgentRuntime((request, stream, token) -> {
            if (request.messages().size() == 1) {
                return parallel ? new LlmResponse("", "", List.of(CALL, sibling), "tool_calls", null) : call();
            }
            var timeout = request.messages().get(2);
            assertThat(timeout.toolCallId()).isEqualTo(CALL.id());
            assertThat(timeout.isToolError()).isTrue();
            assertThat(timeout.content()).contains("超时");
            if (parallel) {
                assertThat(request.messages().getLast()).isEqualTo(
                        LlmMessage.toolResult(sibling.id(), sibling.name(), "ready", false));
            }
            return answer();
        });
        var result = runtime.execute(new RunContext("", List.of(), "question", List.of(tool), null), null, parent);
        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(result.toolCallsCount()).isEqualTo(parallel ? 2 : 1);
        assertThat(cancelled.getCount()).isZero();
        assertThat(parent.isCancelled()).isFalse();
        assertThat(parent.listenerCount()).isZero();
    }

    @Test
    void rejectsDuplicateBindingsBeforeCallingModelAndNeverDispatchesUnknownNames() {
        var tool = new Lookup() {
            @Override public ToolResult execute(ToolCall call, int limit, CancellationToken token) {
                throw new AssertionError();
            }
        };
        var attempts = new AtomicInteger();
        var runtime = new AgentRuntime((request, stream, token) -> {
            if (attempts.incrementAndGet() == 1) return call();
            assertThat(request.messages().getLast().isToolError()).isTrue();
            return answer();
        });
        assertThatThrownBy(() -> runtime.execute(new RunContext("", List.of(), "q", List.of(tool, tool), null), null, null))
                .isInstanceOf(IllegalArgumentException.class);
        assertThat(attempts.get()).isZero();
        var events = new ArrayList<AgentEvent>();
        var result = runtime.execute(new RunContext("", List.of(), "q", List.of(), null), events::add, null);
        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(events.toString()).doesNotContain("private-key");
    }

    @Test
    void terminalStepNeverReplaysVisibleOutputOnOptionFallback() {
        var attempts = new AtomicInteger();
        var runtime = new AgentRuntime((request, stream, token) -> {
            attempts.incrementAndGet();
            stream.onTextDelta("visible");
            throw new ModelException(ModelException.Kind.RETRY_WITH_DEFAULTS, "unsupported");
        });
        var options = new RunOptions(1, 10, 1000, 8192, null, null);
        var result = runtime.execute(new RunContext("", List.of(), "q", List.of(), options), null, null);
        assertThat(result.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(attempts.get()).isOne();
    }

    @Test
    void neverInvokesUnavailableToolEvenIfTheModelGuessesItsName() {
        var tool = new Lookup() {
            @Override public boolean available() { return false; }
            @Override public ToolResult execute(ToolCall call, int limit, CancellationToken token) {
                throw new AssertionError("unavailable tool executed");
            }
        };
        var runtime = new AgentRuntime((request, stream, token) -> {
            assertThat(request.tools()).isEmpty();
            if (request.messages().size() == 1) return call();
            assertThat(request.messages().getLast().isToolError()).isTrue();
            return answer();
        });
        var result = runtime.execute(new RunContext("", List.of(), "q", List.of(tool), null), null, null);
        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
    }

    @Test
    void finalToolChoiceCanFallBackAfterPreStreamRetries() {
        var attempts = new AtomicInteger();
        var runtime = new AgentRuntime((request, stream, token) -> {
            int attempt = attempts.incrementAndGet();
            if (attempt <= 2) throw new ModelException(ModelException.Kind.RETRYABLE, "busy");
            if (attempt == 3) throw new ModelException(ModelException.Kind.UNSUPPORTED_TOOL_CHOICE, "unsupported");
            assertThat(request.tools()).isEmpty();
            return answer();
        });
        var tool = new Lookup() {
            @Override public ToolResult execute(ToolCall call, int limit, CancellationToken token) {
                throw new AssertionError();
            }
        };
        var options = new RunOptions(1, 10, 1000, 8192, null, null);
        var result = runtime.execute(new RunContext("", List.of(), "q", List.of(tool), options), null, null);
        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(attempts.get()).isEqualTo(4);
    }

    @Test
    void sensitiveToolsRequireExplicitSafeProjections() {
        var history = new ArrayList<LlmMessage>();
        var events = new ArrayList<AgentEvent>();
        var tool = new Lookup() {
            @Override public boolean sensitive() { return true; }
            @Override public ToolResult execute(ToolCall call, int limit, CancellationToken token) {
                return new ToolResult(false, "private-data", 1);
            }
        };
        var runtime = new AgentRuntime((request, stream, token) -> {
            if (request.messages().size() == 1) return call();
            assertThat(request.messages().getLast().content()).isEqualTo("private-data");
            return answer();
        });
        var recorder = new RunRecorder() {
            @Override public void recordMessage(LlmMessage message) { history.add(message); }
        };
        var context = new RunContext(1, "", List.of(), "q", List.of(tool), RunOptions.DEFAULT, recorder);
        assertThat(runtime.execute(context, events::add, null).status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(history.toString() + events).doesNotContain("private-key", "private-data");
    }

    @Test
    void deadlineStopsWaitingForAModelThatIgnoresCancellation() {
        var release = new CountDownLatch(1);
        var runtime = new AgentRuntime((request, stream, token) -> {
            try {
                release.await(4, java.util.concurrent.TimeUnit.SECONDS);
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
            }
            return answer();
        });
        var options = new RunOptions(1, 1, 1000, 8192, null, null);
        try {
            var result = runtime.execute(new RunContext("", List.of(), "q", List.of(), options), null, null);
            assertThat(result.status()).isEqualTo(AgentRunStatus.TIMEOUT);
            assertThat(result.durationMs()).isLessThan(3000);
        } finally {
            release.countDown();
        }
    }

    private static LlmResponse call() {
        return new LlmResponse("", "", List.of(CALL), "tool_calls", null);
    }

    private static LlmResponse answer() {
        return new LlmResponse("done", "", List.of(), "stop", null);
    }
}
