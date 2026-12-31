package com.agentfoundry.assembly;

import com.agentfoundry.agent.AgentRuntimeSpec;
import com.agentfoundry.knowledge.KnowledgeRetrievalService;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.runtime.AgentRuntime;
import com.agentfoundry.runtime.api.*;
import com.agentfoundry.skill.SkillDirectory;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.*;

class SkillContextTest {
    private final SkillDirectory directory = mock(SkillDirectory.class);
    private final SkillDirectory.Summary skill = new SkillDirectory.Summary(1, "weekly", "生成周报", true, 3, 1);
    private final AgentRuntimeSpec agent = new AgentRuntimeSpec(7, "agent", "NATIVE", 2L, "sys", null, null,
            10, 180, 8000, 20, true, List.of(), "AUTO", 5, 0.3, 6000, List.of(), false, List.of(skill));
    private final ToolCall load = new ToolCall("call1", "load_skill", "{\"name\":\"weekly\"}");
    private final ToolCall read = new ToolCall("call2", "read_skill_resource",
            "{\"skill\":\"weekly\",\"path\":\"references/plan.md\"}");
    private final List<LlmMessage> stored = new ArrayList<>();

    private RunContext build(String question) {
        var builder = new RunContextBuilder(mock(McpToolRouter.class), mock(KnowledgeRetrievalService.class),
                new ObjectMapper(), directory);
        var recorder = new RunRecorder() {
            @Override public void recordMessage(LlmMessage message) { stored.add(message); }
        };
        return builder.build(agent, new RunInput(12, List.of(), "张三: " + question, question, recorder, ignored -> {}),
                RunOptions.DEFAULT, true, CancellationToken.none());
    }

    @ParameterizedTest
    @ValueSource(strings = {"生成周报", "/weekly 生成周报"})
    void progressiveLoadingAndManualActivationUseTheSameAuthorizedPath(String question) {
        var context = build(question);
        assertThat(context.systemPrompt()).contains("weekly", "生成周报").doesNotContain("内部指令", "plan.md");
        verifyNoInteractions(directory);
        when(directory.load(7, skill)).thenReturn(new SkillDirectory.Instructions("内部指令", List.of("references/plan.md")));
        when(directory.read(7, skill, "references/plan.md")).thenReturn("私有模板");
        var events = new ArrayList<AgentEvent>();
        var runtime = new AgentRuntime((request, stream, token) -> {
            var messages = request.messages();
            if (messages.size() == 1) {
                assertThat(question).doesNotStartWith("/");
                return new LlmResponse("", "", List.of(load), "tool_calls", null);
            }
            if (messages.size() == 3) {
                assertThat(messages.getLast().content()).contains("内部指令", "references/plan.md");
                return new LlmResponse("", "", List.of(read), "tool_calls", null);
            }
            assertThat(messages.getLast().content()).isEqualTo("私有模板");
            return new LlmResponse("周报完成", "", List.of(), "stop", null);
        });
        var result = runtime.execute(context, events::add, null);
        assertThat(result.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(result.toolCallsCount()).isEqualTo(2);
        assertThat(result.stepsCount()).isEqualTo(question.startsWith("/") ? 2 : 3);
        assertThat(stored.toString()).contains("已加载技能 weekly v3", "已读取 weekly v3")
                .doesNotContain("内部指令", "私有模板");
        assertThat(events.toString()).contains("已加载技能 weekly v3").doesNotContain("内部指令", "私有模板");
        var next = build("继续");
        assertThat(next.tools().getLast().execute(read, 8000, CancellationToken.none()).isError()).isTrue();
        verify(directory, times(1)).read(7, skill, "references/plan.md");
    }

    @Test
    void rejectsGuessedSkillsAndPathsAndPartialInstructions() {
        var context = build("/another 测试");
        var loader = context.tools().getFirst();
        var reader = context.tools().getLast();
        var token = CancellationToken.none();
        assertThat(loader.initialCall()).isNull();
        for (String args : List.of("{}", "{\"name\":\"another\"}", "{\"name\":\"weekly\",\"id\":2}",
                "{\"name\":\"another\",\"name\":\"weekly\"}", "{}", "[]")) {
            assertThat(loader.execute(new ToolCall("c", "load_skill", args), 500, token).isError()).isTrue();
        }
        verifyNoInteractions(directory);
        when(directory.load(7, skill)).thenReturn(new SkillDirectory.Instructions("x".repeat(501), List.of("references/plan.md")));
        assertThat(loader.execute(load, 500, token).isError()).isTrue();
        assertThat(reader.execute(read, 500, token).isError()).isTrue();
        assertThat(loader.execute(load, 8000, token).isError()).isFalse();
        var guessed = new ToolCall("c", "read_skill_resource", "{\"skill\":\"weekly\",\"path\":\"../plan.md\"}");
        assertThat(reader.execute(guessed, 500, token).isError()).isTrue();
        verify(directory, never()).read(anyLong(), any(), anyString());
        when(directory.read(7, skill, "references/plan.md")).thenReturn("x".repeat(451) + "🌈结尾");
        assertThat(reader.execute(read, 500, token).content()).endsWith("[未完，nextOffset=451]");
        var more = new ToolCall("c", "read_skill_resource", read.argumentsJson().replace("}", ",\"offset\":451}"));
        assertThat(reader.execute(more, 500, token).content()).isEqualTo("🌈结尾");
    }
}
