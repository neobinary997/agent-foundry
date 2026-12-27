package com.agentfoundry.runtime;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.knowledge.retrieval.KnowledgeHit;
import com.agentfoundry.knowledge.retrieval.KnowledgeRetrievalService;
import com.agentfoundry.persistence.entity.AgentEntity;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.ObjectMapper;

import java.time.Duration;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class KnowledgeSearchToolTest {
    private final ObjectMapper json = new ObjectMapper();
    private final KnowledgeRetrievalService retrieval = mock(KnowledgeRetrievalService.class);
    private final AgentEntity agent = new AgentEntity();
    private final CancellationToken token = new CancellationToken();
    private final ToolCall call = new ToolCall("1", KnowledgeSearchTool.NAME, "{\"query\":\" 上海住宿费 \"}");

    KnowledgeSearchToolTest() {
        agent.setId(11L);
        agent.setKnowledgeMode("TOOL");
        agent.setKnowledgeBaseIds(new Long[]{42L});
        agent.setKnowledgeTopK(2);
        agent.setKnowledgeMinScore(0.7);
    }

    @ParameterizedTest
    @ValueSource(strings = {"", "null", "{}", "[]", "{\"query\":3}", "{\"query\":\"   \"}",
            "{\"query\":\"财务\",\"baseId\":1}", "{\"query\":\"财务\",\"query\":\"其他\"}", "{\"query\":\"财务\"}{}"})
    void rejectsEverythingExceptOneNonBlankString(String arguments) {
        var tool = new KnowledgeSearchTool(agent, retrieval, json);
        var response = tool.execute(new ToolCall("1", KnowledgeSearchTool.NAME, arguments), 500, token);
        assertThat(response.status()).isEqualTo("FAILED");
        assertThat(response.tool().isError()).isTrue();
        assertThat(response.tool().content()).doesNotContain("财务");
        verifyNoInteractions(retrieval);
    }

    @Test
    void attemptsIncludeFailuresAndEmptyResultsAndStopWithinAStep() {
        var tool = new KnowledgeSearchTool(agent, retrieval, json);
        when(retrieval.searchForAgent(eq(11L), eq(List.of(42L)), eq("上海住宿费"), eq(2), eq(0.7), any()))
                .thenThrow(new IllegalStateException("private")).thenReturn(List.of());
        assertThat(tool.execute(new ToolCall("1", KnowledgeSearchTool.NAME, "{}"), 500, token).status()).isEqualTo("FAILED");
        var failure = tool.execute(call, 500, token);
        assertThat(failure.status()).isEqualTo("FAILED");
        assertThat(failure.tool().content()).doesNotContain("private");
        assertThat(tool.execute(call, 500, token).status()).isEqualTo("EMPTY");
        assertThat(tool.available()).isFalse();
        assertThat(tool.execute(call, 500, token).status()).isEqualTo("LIMIT");
        verify(retrieval, times(2)).searchForAgent(eq(11L), eq(List.of(42L)), eq("上海住宿费"), eq(2), eq(0.7), any());
    }

    @Test
    void repeatedResultsKeepTheirIdsAndOnlyNewContentConsumesBudget() {
        agent.setKnowledgeMaxChars(5);
        var tool = new KnowledgeSearchTool(agent, retrieval, json);
        var first = hit(5, "标准");
        when(retrieval.searchForAgent(anyLong(), any(), any(), anyInt(), anyDouble(), any()))
                .thenReturn(List.of(first)).thenReturn(List.of(first, hit(3, "上海😀摘要")));
        var response = tool.execute(call, 500, token);
        assertThat(json.readTree(response.tool().content()).get(0).path("id").asInt()).isOne();
        response = tool.execute(call, 500, token);
        assertThat(response.hits()).containsExactly(hit(3, "上海😀"));
        var row = json.readTree(response.tool().content()).get(0);
        assertThat(row.path("id").asInt()).isEqualTo(2);
        assertThat(row.path("content").asString()).isEqualTo("上海😀");
        assertThat(tool.available()).isFalse();
        assertThat(tool.execute(call, 500, token).status()).isEqualTo("LIMIT");
    }

    @Test
    void serializedOutputFitsEvenWithEscapedCharacters() {
        var tool = new KnowledgeSearchTool(agent, retrieval, json);
        String text = "😀\n\"\\中".repeat(300);
        when(retrieval.searchForAgent(anyLong(), any(), any(), anyInt(), anyDouble(), any()))
                .thenReturn(List.of(hit(5, text)));
        var response = tool.execute(call, 500, token);
        assertThat(response.status()).isEqualTo("HIT");
        assertThat(response.tool().content()).hasSizeLessThanOrEqualTo(500);
        String part = json.readTree(response.tool().content()).get(0).path("content").asString();
        assertThat(part).isNotBlank().isNotEqualTo(text);
        assertThat(text).startsWith(part);
        assertThat(Character.isHighSurrogate(part.charAt(part.length() - 1))).isFalse();
        var repeated = tool.execute(call, 500, token);
        assertThat(repeated.status()).isEqualTo("EMPTY");
        assertThat(repeated.hits()).isEmpty();
        assertThat(repeated.tool().content()).contains("1").doesNotContain(part);
    }

    @Test
    void toolTimeoutCancelsOnlyTheChildRequest() throws InterruptedException {
        var tool = new KnowledgeSearchTool(agent, retrieval, json, Duration.ofMillis(500));
        var cancelled = new CountDownLatch(1);
        when(retrieval.searchForAgent(anyLong(), any(), any(), anyInt(), anyDouble(), any())).thenAnswer(invocation -> {
            CancellationToken child = invocation.getArgument(5);
            child.onCancel(cancelled::countDown);
            cancelled.await(5, TimeUnit.SECONDS);
            return List.of(hit(1, "不应返回"));
        });
        var response = tool.execute(call, 500, token);
        assertThat(response.status()).isEqualTo("FAILED");
        assertThat(response.tool().content()).contains("超时").doesNotContain("不应返回");
        assertThat(cancelled.await(2, TimeUnit.SECONDS)).isTrue();
        assertThat(token.isCancelled()).isFalse();
        assertThat(tool.available()).isTrue();
    }

    @Test
    void runCancellationPropagatesAndPreventsLaterCalls() {
        var tool = new KnowledgeSearchTool(agent, retrieval, json);
        var childCancelled = new CountDownLatch(1);
        when(retrieval.searchForAgent(anyLong(), any(), any(), anyInt(), anyDouble(), any())).thenAnswer(invocation -> {
            CancellationToken child = invocation.getArgument(5);
            child.onCancel(childCancelled::countDown);
            token.cancel();
            return List.of(hit(1, "不应返回"));
        });
        var response = tool.execute(call, 500, token);
        assertThat(childCancelled.getCount()).isZero();
        assertThat(response.status()).isEqualTo("FAILED");
        assertThat(response.hits()).isEmpty();
        assertThat(tool.execute(call, 500, token).status()).isEqualTo("FAILED");
        verify(retrieval).searchForAgent(anyLong(), any(), any(), anyInt(), anyDouble(), any());
    }

    private KnowledgeHit hit(long id, String content) {
        return new KnowledgeHit(42, "制度", 2, "手册", id, 0, "第二章", content, 0.9);
    }
}
