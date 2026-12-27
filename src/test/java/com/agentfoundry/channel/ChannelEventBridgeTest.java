package com.agentfoundry.channel;

import com.agentfoundry.runtime.AgentEvent;
import com.agentfoundry.runtime.RunFailureCode;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

import java.util.concurrent.atomic.AtomicLong;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoMoreInteractions;

class ChannelEventBridgeTest {

    @Test
    void forwardsSafeEventsAndDropsReasoningAndToolPayloads() {
        var sink = mock(StreamingReplySink.class);
        var startedRunId = new AtomicLong();
        var bridge = new ChannelEventBridge(sink, startedRunId::set);

        bridge.onEvent(new AgentEvent.RunStarted(42L, 7L));
        bridge.onEvent(new AgentEvent.StepStarted(1));
        bridge.onEvent(new AgentEvent.ReasoningDelta("private reasoning"));
        bridge.onEvent(new AgentEvent.ToolCallStarted("c1", "dbx_list_tables", "DBX Desktop / dbx_list_tables", "{\"secret\":1}"));
        bridge.onEvent(new AgentEvent.ToolCallStarted("c2", "bad name / with spaces", "bad name", "{\"secret\":2}"));
        bridge.onEvent(new AgentEvent.ToolCallFinished("c1", "DBX Desktop / dbx_list_tables", false, 5, "private preview"));
        bridge.onEvent(new AgentEvent.StepFinished(1, "tool_calls", 100, 20, 120L, 1, true));
        bridge.onEvent(new AgentEvent.TextDelta("hello"));
        bridge.onEvent(new AgentEvent.RunCompleted(42L, "final answer", 1, 10, 5));

        assertEquals(42L, startedRunId.get());
        verify(sink).onToolProgress("dbx_list_tables");
        verify(sink).onToolProgress(null);
        verify(sink).onTextDelta("hello");
        verify(sink).onCompleted("final answer");
        verifyNoMoreInteractions(sink);
    }

    @ParameterizedTest
    @CsvSource({
            "MAX_STEPS_EXCEEDED, 任务步骤已达到上限，请拆分问题后重试。",
            "TIMEOUT, 任务处理超时，请稍后重试。",
            "CANCELLED, 任务已取消。",
            "LLM_ERROR, 处理失败，请稍后重试。",
            "CONFIGURATION_ERROR, 处理失败，请稍后重试。",
            "KNOWLEDGE_ERROR, 处理失败，请稍后重试。",
            "INTERNAL_ERROR, 处理失败，请稍后重试。"
    })
    void translatesFailureCodesToSafeChannelMessages(RunFailureCode code, String expectedMessage) {
        var sink = mock(StreamingReplySink.class);
        var bridge = new ChannelEventBridge(sink, null);

        bridge.onEvent(new AgentEvent.RunFailed(1L, code, "raw internal secret"));

        verify(sink).onFailed(expectedMessage);
        verifyNoMoreInteractions(sink);
    }
}
