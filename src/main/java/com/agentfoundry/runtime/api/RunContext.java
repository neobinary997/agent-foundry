package com.agentfoundry.runtime.api;

import java.util.List;
import java.util.Objects;

/** Immutable inputs for one turn. Stateful tools must be scoped to this run. */
public record RunContext(long runId, String systemPrompt, List<LlmMessage> historyMessages, String currentUserPrompt,
                         List<Tool> tools, RunOptions options, RunRecorder recorder) {
    public RunContext {
        Objects.requireNonNull(currentUserPrompt);
        historyMessages = List.copyOf(historyMessages);
        tools = List.copyOf(tools);
        options = Objects.requireNonNullElse(options, RunOptions.DEFAULT);
        recorder = Objects.requireNonNullElse(recorder, RunRecorder.NOOP);
    }

    public RunContext(String systemPrompt, List<LlmMessage> history, String prompt, List<Tool> tools, RunOptions options) {
        this(0, systemPrompt, history, prompt, tools, options, RunRecorder.NOOP);
    }
}
