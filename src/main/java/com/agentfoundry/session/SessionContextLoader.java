package com.agentfoundry.session;

import com.agentfoundry.assembly.RunContextBuilder;
import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.session.ChatMessageMapper.HistoryRow;
import org.springframework.stereotype.Component;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Objects;

@Component
public class SessionContextLoader {

    private final ChatMessageMapper chatMessageMapper;
    private final ObjectMapper json;

    public SessionContextLoader(ChatMessageMapper chatMessageMapper, ObjectMapper json) {
        this.chatMessageMapper = chatMessageMapper;
        this.json = json;
    }

    public List<LlmMessage> loadHistory(long sessionId, int historyWindowSize, ChatType chatType, Long ownerUserId) {
        int limit = historyWindowSize > 0 ? historyWindowSize : 20;
        var rows = chatMessageMapper.findRecentTurns(sessionId, limit, ownerUserId);
        var messages = new ArrayList<LlmMessage>();
        for (int i = 0; i < rows.size(); i++) {
            var row = rows.get(i);
            if ("USER".equals(row.role())) {
                messages.add(LlmMessage.user(formatUserPrompt(chatType, row.senderName(), row.content())));
            } else if ("ASSISTANT".equals(row.role())) {
                if (row.toolCallsJson() != null) {
                    i = appendToolStep(rows, i, messages);
                } else if (row.content() != null && !row.content().isBlank()) {
                    messages.add(LlmMessage.assistant(row.content(), null, List.of()));
                }
            }
        }
        return List.copyOf(messages);
    }

    private int appendToolStep(List<HistoryRow> rows, int index, List<LlmMessage> messages) {
        var step = rows.get(index);
        var results = new HashMap<String, HistoryRow>();
        int end = index + 1;
        while (end < rows.size() && "TOOL".equals(rows.get(end).role())
                && Objects.equals(step.runId(), rows.get(end).runId())) {
            var result = rows.get(end++);
            if (results.containsKey(result.toolCallId())) {
                results.put(result.toolCallId(), null);
            } else {
                results.put(result.toolCallId(), result);
            }
        }

        var calls = new ArrayList<ToolCall>();
        var replies = new ArrayList<LlmMessage>();
        var storedCalls = parseCalls(step.toolCallsJson());
        var ids = new HashSet<String>();
        for (var call : storedCalls) {
            if (call != null && !ids.add(call.id())) results.remove(call.id());
        }
        for (var call : storedCalls) {
            if (call == null || call.id() == null || call.id().isBlank() || !RunContextBuilder.isMcpTool(call.name())) {
                continue;
            }
            var result = results.remove(call.id());
            if (result == null || !call.name().equals(result.toolName()) || result.content() == null) continue;
            if (call.argumentsJson() == null || call.argumentsJson().isBlank()) {
                // The router treats an omitted argument object as a no-argument call.
                call = new ToolCall(call.id(), call.name(), "{}");
            } else if (!validArguments(call.argumentsJson())) {
                continue;
            }
            calls.add(call);
            replies.add(LlmMessage.toolResult(call.id(), call.name(), result.content(), result.toolError()));
        }
        if (!calls.isEmpty()) {
            messages.add(LlmMessage.assistant(null, null, calls));
            messages.addAll(replies);
        }
        return end - 1;
    }

    private boolean validArguments(String arguments) {
        try {
            return json.readTree(arguments).isObject();
        } catch (RuntimeException malformed) {
            return false;
        }
    }

    private List<ToolCall> parseCalls(String stored) {
        try {
            List<ToolCall> calls = json.readValue(stored, new TypeReference<>() {});
            return calls == null ? List.of() : calls;
        } catch (RuntimeException malformed) {
            return List.of();
        }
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
