package com.agentfoundry.session;

import com.agentfoundry.assembly.KnowledgeTrace;

import java.util.List;

public record AgentRunDetailView(
        AgentRunView run,
        List<ChatMessageView> messages,
        KnowledgeTrace knowledge
) {
}
