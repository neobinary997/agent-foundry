package com.agentfoundry.session;

import com.agentfoundry.gateway.LlmMessage;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.persistence.entity.ChatMessageEntity;
import com.agentfoundry.persistence.mapper.ChatMessageMapper;
import com.agentfoundry.runtime.RunTools;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

@Component
public class SessionContextLoader {

    private static final Logger log = LoggerFactory.getLogger(SessionContextLoader.class);

    private final ChatMessageMapper chatMessageMapper;
    private final ObjectMapper objectMapper;

    public SessionContextLoader(ChatMessageMapper chatMessageMapper, ObjectMapper objectMapper) {
        this.chatMessageMapper = chatMessageMapper;
        this.objectMapper = objectMapper;
    }

    public List<LlmMessage> loadHistory(long sessionId, int historyWindowSize, ChatType chatType, Long ownerUserId) {
        int limit = historyWindowSize > 0 ? historyWindowSize : 20;
        List<ChatMessageEntity> recent = chatMessageMapper.findRecentBySessionId(sessionId, limit, ownerUserId);
        return repairAndConvert(recent, chatType);
    }

    public List<LlmMessage> repairAndConvert(List<ChatMessageEntity> recent, ChatType chatType) {
        if (recent == null || recent.isEmpty()) {
            return List.of();
        }

        // Skip leading messages until the first valid USER message
        int startIndex = 0;
        while (startIndex < recent.size() && !"USER".equalsIgnoreCase(recent.get(startIndex).getRole())) {
            startIndex++;
        }
        if (startIndex >= recent.size()) {
            return List.of();
        }

        List<LlmMessage> result = new ArrayList<>();
        int i = startIndex;
        while (i < recent.size()) {
            ChatMessageEntity msg = recent.get(i);
            String role = msg.getRole() != null ? msg.getRole().toUpperCase() : "";

            switch (role) {
                case "USER" -> {
                    result.add(LlmMessage.user(formatUserPrompt(chatType, msg.getSenderName(), msg.getContent())));
                    i++;
                }
                case "ASSISTANT" -> {
                    var storedCalls = parseToolCalls(msg.getToolCallsJson());
                    List<ToolCall> toolCalls = storedCalls.stream()
                            .filter(call -> !RunTools.isKnowledgeSearch(call.name())).toList();
                    if (toolCalls.isEmpty()) {
                        if (storedCalls.isEmpty() || (msg.getContent() != null && !msg.getContent().isBlank())) {
                            result.add(LlmMessage.assistant(msg.getContent(), msg.getReasoningContent(), List.of()));
                        }
                        i++;
                    } else {
                        // Ensure all tool_calls have matching following TOOL results to avoid provider 400 errors
                        Set<String> expectedIds = new LinkedHashSet<>();
                        for (ToolCall tc : toolCalls) {
                            if (tc.id() != null && !tc.id().isBlank()) {
                                expectedIds.add(tc.id());
                            }
                        }
                        List<LlmMessage> followingTools = new ArrayList<>();
                        Set<String> matchedIds = new LinkedHashSet<>();
                        int j = i + 1;
                        while (j < recent.size() && "TOOL".equalsIgnoreCase(recent.get(j).getRole())) {
                            ChatMessageEntity toolMsg = recent.get(j);
                            if (!RunTools.isKnowledgeSearch(toolMsg.getToolName())
                                    && toolMsg.getToolCallId() != null && expectedIds.contains(toolMsg.getToolCallId())) {
                                matchedIds.add(toolMsg.getToolCallId());
                                followingTools.add(LlmMessage.toolResult(
                                        toolMsg.getToolCallId(),
                                        toolMsg.getToolName(),
                                        toolMsg.getContent() != null ? toolMsg.getContent() : "",
                                        Boolean.TRUE.equals(toolMsg.getIsToolError())
                                ));
                            }
                            j++;
                        }
                        if (!expectedIds.isEmpty() && matchedIds.containsAll(expectedIds)) {
                            result.add(LlmMessage.assistant(msg.getContent(), msg.getReasoningContent(), toolCalls));
                            result.addAll(followingTools);
                        } else if (msg.getContent() != null && !msg.getContent().isBlank()) {
                            result.add(LlmMessage.assistant(msg.getContent(), msg.getReasoningContent(), List.of()));
                        }
                        i = j;
                    }
                }
                case "TOOL" -> {
                    // Orphan TOOL message without preceding ASSISTANT(tool_calls): skip
                    i++;
                }
                default -> i++;
            }
        }
        return List.copyOf(result);
    }

    public static String formatUserPrompt(ChatType chatType, String senderName, String content) {
        String safeContent = content == null ? "" : content;
        if (chatType == ChatType.GROUP) {
            String name = (senderName == null || senderName.isBlank()) ? "群成员" : senderName.trim();
            return "[" + name + "]: " + safeContent;
        }
        return safeContent;
    }

    private List<ToolCall> parseToolCalls(String toolCallsJson) {
        if (toolCallsJson == null || toolCallsJson.isBlank()) {
            return List.of();
        }
        try {
            List<ToolCall> list = objectMapper.readValue(toolCallsJson, new TypeReference<>() {});
            return list == null ? List.of() : list;
        } catch (RuntimeException ex) {
            log.warn("Failed to parse tool_calls_json during context loading: {}", ex.getClass().getSimpleName());
            return List.of();
        }
    }
}
