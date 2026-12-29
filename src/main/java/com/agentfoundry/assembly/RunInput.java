package com.agentfoundry.assembly;

import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.RunRecorder;

import java.util.List;
import java.util.function.Consumer;

/** Supplied by the session owner after dequeue. The raw question excludes channel-specific prefixes. */
public record RunInput(long runId, List<LlmMessage> historyMessages, String currentUserPrompt, String rawQuestion,
                       RunRecorder recorder, Consumer<KnowledgeTrace> trace) {
    public RunInput {
        historyMessages = List.copyOf(historyMessages);
    }
}
