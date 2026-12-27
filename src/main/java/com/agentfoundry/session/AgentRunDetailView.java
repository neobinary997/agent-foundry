package com.agentfoundry.session;

import com.agentfoundry.runtime.KnowledgeTrace;

import java.util.List;

public record AgentRunDetailView(
        AgentRunView run,
        List<ChatMessageView> messages,
        KnowledgeTrace knowledge
) {
}
