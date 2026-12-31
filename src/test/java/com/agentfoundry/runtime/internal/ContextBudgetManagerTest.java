package com.agentfoundry.runtime.internal;

import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.LlmRole;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.runtime.api.ModelException;
import com.agentfoundry.runtime.api.Tool;
import com.agentfoundry.runtime.api.ToolDefinition;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

class ContextBudgetManagerTest {

    private final ObjectMapper objectMapper = new ObjectMapper();

    @Test
    void retainsCurrentInstructionsOrRejectsAnImpossibleBudget() {
        Tool tool = mock(Tool.class);
        when(tool.definition()).thenReturn(new ToolDefinition("guide", "guide", java.util.Map.of()));
        when(tool.timeoutSeconds()).thenReturn(10);
        when(tool.retainResult()).thenReturn(true);
        var tools = new RunTools(List.of(tool));
        var instructions = LlmMessage.toolResult("a", "guide", "必读".repeat(450), false);
        var messages = List.of(LlmMessage.user("任务"), instructions,
                LlmMessage.toolResult("b", "lookup", "数据".repeat(1800), false),
                LlmMessage.assistant("", null, List.of(new ToolCall("c", "lookup", "{}"))),
                LlmMessage.toolResult("c", "lookup", "新结果", false));
        var manager = new ContextBudgetManager(2000, 200, objectMapper, tools);
        var prepared = manager.prepare("sys", List.of(), messages, 0);
        assertThat(prepared.messages().get(1)).isEqualTo(instructions);
        assertThat(prepared.maskedToolResults()).isEqualTo(1);
        var tiny = new ContextBudgetManager(500, 100, objectMapper, tools);
        assertThatThrownBy(() -> tiny.prepare("sys", List.of(), messages, 0)).isInstanceOf(ModelException.class);
    }

    @Test
    void largeHistoryUpdatesCostsWithoutMutatingInputOrSplittingTurns() {
        var manager = new ContextBudgetManager(65_536, 4096, objectMapper);
        var messages = new java.util.ArrayList<LlmMessage>();
        for (int i = 0; i < 20; i++) {
            messages.add(LlmMessage.user("第" + i + "轮"));
            for (int j = 0; j < 5; j++) {
                var call = new ToolCall("c" + i + "_" + j, "mcp_1__orders", "{}");
                messages.add(LlmMessage.assistant("", null, List.of(call)));
                messages.add(LlmMessage.toolResult(call.id(), call.name(), "订单".repeat(4000), false));
            }
            messages.add(LlmMessage.assistant("回答", null, List.of()));
        }
        messages.add(LlmMessage.user("继续"));
        var original = List.copyOf(messages);
        var result = manager.prepare("sys", List.of(), messages, messages.size() - 1);
        assertThat(result.maskedToolResults()).isGreaterThan(90);
        assertThat(result.droppedHistoryTurns()).isZero();
        assertThat(result.messages()).hasSameSizeAs(original);
        assertThat(messages).isEqualTo(original);
        assertThat(manager.prepare("sys", List.of(), result.messages(), result.messages().size() - 1)
                .estimatedPromptTokens()).isEqualTo(result.estimatedPromptTokens());
    }

    @Test
    void leavesMessagesUntouchedWhenWithinSoftBudget() {
        var manager = new ContextBudgetManager(65_536, 4096, objectMapper);
        List<LlmMessage> messages = List.of(
                LlmMessage.user("查一下订单"),
                LlmMessage.assistant("", null, List.of(new ToolCall("c1", "mcp_1__get_order", "{}"))),
                LlmMessage.toolResult("c1", "mcp_1__get_order", "a".repeat(2000), false)
        );

        var prepared = manager.prepare("You are helpful.", List.of(), messages, 0);

        assertThat(prepared.compacted()).isFalse();
        assertThat(prepared.maskedToolResults()).isZero();
        assertThat(prepared.droppedHistoryTurns()).isZero();
        assertThat(prepared.messages()).isEqualTo(messages);
    }

    @Test
    void masksOlderToolResultsWhileKeepingLatestToolStepRaw() {
        var manager = new ContextBudgetManager(1600, 256, objectMapper);
        String oldPayload = "OLD_PAYLOAD_" + "x".repeat(3200);
        String latestPayload = "LATEST_PAYLOAD_" + "y".repeat(1000);

        List<LlmMessage> messages = List.of(
                LlmMessage.user("查订单和库存"),
                LlmMessage.assistant("", null, List.of(new ToolCall("c1", "mcp_1__get_order", "{}"))),
                LlmMessage.toolResult("c1", "mcp_1__get_order", oldPayload, false),
                LlmMessage.assistant("", null, List.of(new ToolCall("c2", "mcp_1__get_stock", "{}"))),
                LlmMessage.toolResult("c2", "mcp_1__get_stock", latestPayload, false)
        );

        var prepared = manager.prepare("sys", List.of(), messages, 0);

        assertThat(prepared.compacted()).isTrue();
        assertThat(prepared.maskedToolResults()).isEqualTo(1);
        assertThat(prepared.droppedHistoryTurns()).isZero();
        // Old tool output is masked while keeping toolCallId pairing
        assertThat(prepared.messages().get(2).role()).isEqualTo(LlmRole.TOOL);
        assertThat(prepared.messages().get(2).toolCallId()).isEqualTo("c1");
        assertThat(prepared.messages().get(2).content()).contains("已折叠较早的工具输出", "OLD_PAYLOAD_", "以本轮列表为准");
        // Latest tool step stays raw
        assertThat(prepared.messages().get(4).content()).isEqualTo(latestPayload);
    }

    @Test
    void dropsOldestCompleteHistoryTurnsWithoutTouchingCurrentTurn() {
        var manager = new ContextBudgetManager(1200, 200, objectMapper);
        List<LlmMessage> messages = List.of(
                LlmMessage.user("第一轮问题 " + "甲".repeat(350)),
                LlmMessage.assistant("第一轮回答 " + "乙".repeat(350), null, List.of()),
                LlmMessage.user("第二轮问题 " + "丙".repeat(350)),
                LlmMessage.assistant("第二轮回答 " + "丁".repeat(350), null, List.of()),
                LlmMessage.user("当前问题")
        );

        var prepared = manager.prepare("sys", List.of(), messages, 4);

        assertThat(prepared.compacted()).isTrue();
        assertThat(prepared.droppedHistoryTurns()).isGreaterThanOrEqualTo(1);
        assertThat(prepared.messages().getFirst().role()).isEqualTo(LlmRole.USER);
        assertThat(prepared.messages().getLast().content()).isEqualTo("当前问题");
    }

    @Test
    void emergencyShrinksOversizedCurrentStepToolWhenStillOverHardBudget() {
        var manager = new ContextBudgetManager(1000, 200, objectMapper);
        String hugePayload = "HEAD_MARKER_" + "z".repeat(6000) + "_TAIL_MARKER";
        List<LlmMessage> messages = List.of(
                LlmMessage.user("查日志"),
                LlmMessage.assistant("", null, List.of(new ToolCall("c1", "mcp_1__logs", "{}"))),
                LlmMessage.toolResult("c1", "mcp_1__logs", hugePayload, false)
        );

        var prepared = manager.prepare("sys", List.of(), messages, 0);

        assertThat(prepared.compacted()).isTrue();
        String shrunk = prepared.messages().get(2).content();
        assertThat(shrunk.length()).isLessThan(hugePayload.length());
        assertThat(shrunk).contains("HEAD_MARKER_").contains("_TAIL_MARKER").contains("上下文接近上限");
    }

    @Test
    void calibratesEstimateFromActualUpstreamPromptTokens() {
        var manager = new ContextBudgetManager(2000, 400, objectMapper);
        List<LlmMessage> messages = List.of(
                LlmMessage.user("测试"),
                LlmMessage.assistant("", null, List.of(new ToolCall("c1", "mcp_1__t", "{}"))),
                LlmMessage.toolResult("c1", "mcp_1__t", "a".repeat(1600), false),
                LlmMessage.assistant("", null, List.of(new ToolCall("c2", "mcp_1__t", "{}"))),
                LlmMessage.toolResult("c2", "mcp_1__t", "ok", false)
        );

        var before = manager.prepare("sys", List.of(), messages, 0);
        assertThat(before.compacted()).isFalse();

        // Simulate upstream tokenizer counting 2.5x more tokens than our raw heuristic
        manager.observeActualPromptTokens(before.estimatedPromptTokens(), (int) (before.estimatedPromptTokens() * 2.5));

        var after = manager.prepare("sys", List.of(), messages, 0);
        assertThat(after.compacted()).isTrue();
        assertThat(after.maskedToolResults()).isEqualTo(1);
    }
}
