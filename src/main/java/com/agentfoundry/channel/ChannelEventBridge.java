package com.agentfoundry.channel;

import com.agentfoundry.runtime.api.AgentEvent;
import com.agentfoundry.runtime.api.AgentEventListener;
import com.agentfoundry.runtime.api.RunFailureCode;
import com.agentfoundry.session.RunStarted;

import java.util.function.LongConsumer;

final class ChannelEventBridge implements AgentEventListener {

    private static final String DEFAULT_FAILURE_MESSAGE = "处理失败，请稍后重试。";
    private static final String SAFE_TOOL_NAME_PATTERN = "[a-zA-Z0-9_.-]{1,64}";

    private final StreamingReplySink sink;
    private final LongConsumer onRunStarted;

    ChannelEventBridge(StreamingReplySink sink, LongConsumer onRunStarted) {
        this.sink = sink;
        this.onRunStarted = onRunStarted;
    }

    @Override
    public void onEvent(AgentEvent event) {
        if (event == null) {
            return;
        }
        switch (event) {
            case RunStarted started -> {
                if (onRunStarted != null) {
                    onRunStarted.accept(started.runId());
                }
            }
            case AgentEvent.TextDelta delta -> sink.onTextDelta(delta.delta());
            case AgentEvent.ToolCallStarted tool -> sink.onToolProgress(sanitizeToolName(tool.toolName()));
            case AgentEvent.RunCompleted completed -> sink.onCompleted(completed.finalText());
            case AgentEvent.RunFailed failed -> sink.onFailed(toSafeFailureMessage(failed.errorCode()));
            default -> {
                // Reasoning, step metrics, and tool payloads must never reach external channels.
            }
        }
    }

    static String sanitizeToolName(String toolName) {
        if (toolName == null || !toolName.matches(SAFE_TOOL_NAME_PATTERN)) {
            return null;
        }
        return toolName;
    }

    static String toSafeFailureMessage(String code) {
        if (code == null) {
            return DEFAULT_FAILURE_MESSAGE;
        }
        return switch (code) {
            case RunFailureCode.MAX_STEPS_EXCEEDED -> "任务步骤已达到上限，请拆分问题后重试。";
            case RunFailureCode.TIMEOUT -> "任务处理超时，请稍后重试。";
            case RunFailureCode.CANCELLED -> "任务已取消。";
            default -> DEFAULT_FAILURE_MESSAGE;
        };
    }
}
