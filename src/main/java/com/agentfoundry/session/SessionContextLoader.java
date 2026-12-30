package com.agentfoundry.session;

import com.agentfoundry.runtime.api.LlmMessage;
import org.springframework.stereotype.Component;

import java.util.ArrayList;
import java.util.List;

@Component
public class SessionContextLoader {

    private final ChatMessageMapper chatMessageMapper;

    public SessionContextLoader(ChatMessageMapper chatMessageMapper) {
        this.chatMessageMapper = chatMessageMapper;
    }

    public List<LlmMessage> loadHistory(long sessionId, int historyWindowSize, ChatType chatType, Long ownerUserId) {
        int limit = historyWindowSize > 0 ? historyWindowSize : 20;
        var turns = chatMessageMapper.findRecentTurns(sessionId, limit, ownerUserId);
        var messages = new ArrayList<LlmMessage>(turns.size() * 2);
        for (var turn : turns.reversed()) {
            messages.add(LlmMessage.user(formatUserPrompt(chatType, turn.senderName(), turn.question())));
            if (turn.reply() != null && !turn.reply().isBlank()) {
                messages.add(LlmMessage.assistant(turn.reply(), null, List.of()));
            }
        }
        return List.copyOf(messages);
    }

    public static String formatUserPrompt(ChatType chatType, String senderName, String content) {
        String safeContent = content == null ? "" : content;
        if (chatType == ChatType.GROUP) {
            String name = (senderName == null || senderName.isBlank()) ? "群成员" : senderName.trim();
            return "[" + name + "]: " + safeContent;
        }
        return safeContent;
    }
}
