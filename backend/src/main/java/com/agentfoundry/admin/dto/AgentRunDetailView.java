package com.agentfoundry.admin.dto;

import java.util.List;

public record AgentRunDetailView(
        AgentRunView run,
        List<ChatMessageView> messages
) {
}
