package com.agentfoundry.admin.service;

import com.agentfoundry.admin.dto.AgentRunDetailView;
import com.agentfoundry.admin.dto.AgentRunView;
import com.agentfoundry.admin.dto.ChatMessageView;
import com.agentfoundry.admin.dto.PageResult;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.persistence.entity.AgentRunEntity;
import com.agentfoundry.persistence.entity.ChatMessageEntity;
import com.agentfoundry.persistence.mapper.AgentRunMapper;
import com.agentfoundry.persistence.mapper.ChatMessageMapper;
import com.agentfoundry.runtime.KnowledgeTrace;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.util.List;

@Service
public class AgentRunAdminService {

    private final AgentRunMapper agentRunMapper;
    private final ChatMessageMapper chatMessageMapper;
    private final ObjectMapper objectMapper;

    public AgentRunAdminService(
            AgentRunMapper agentRunMapper,
            ChatMessageMapper chatMessageMapper,
            ObjectMapper objectMapper
    ) {
        this.agentRunMapper = agentRunMapper;
        this.chatMessageMapper = chatMessageMapper;
        this.objectMapper = objectMapper;
    }

    @Transactional(readOnly = true)
    public PageResult<AgentRunView> list(
            long ownerUserId,
            Long agentId,
            Long channelId,
            String status,
            String sourceType,
            int page,
            int pageSize
    ) {
        int safePage = Math.max(1, page);
        int safeSize = Math.min(100, Math.max(1, pageSize));
        int offset = (safePage - 1) * safeSize;
        String normalizedStatus = (status != null && !status.isBlank()) ? status.trim().toUpperCase() : null;
        String normalizedSource = (sourceType != null && !sourceType.isBlank()) ? sourceType.trim().toUpperCase() : null;

        long total = agentRunMapper.countAll(ownerUserId, agentId, channelId, normalizedStatus, normalizedSource);
        List<AgentRunView> items = agentRunMapper
                .findAll(ownerUserId, agentId, channelId, normalizedStatus, normalizedSource, safeSize, offset)
                .stream()
                .map(AgentRunView::from)
                .toList();
        return new PageResult<>(items, total, safePage, safeSize);
    }

    @Transactional(readOnly = true)
    public AgentRunDetailView getDetail(Long id, long ownerUserId) {
        AgentRunEntity run = agentRunMapper.findVisibleById(id, ownerUserId);
        if (run == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "运行记录不存在: id=" + id);
        }
        List<ChatMessageView> messages = chatMessageMapper.findByRunId(id, run.getSessionId()).stream()
                .map(this::toMessageView)
                .toList();
        String trace = agentRunMapper.findKnowledge(id);
        return new AgentRunDetailView(AgentRunView.from(run), messages,
                trace == null ? null : objectMapper.readValue(trace, KnowledgeTrace.class));
    }

    public ChatMessageView toMessageView(ChatMessageEntity entity) {
        return new ChatMessageView(
                entity.getId(),
                entity.getSessionId(),
                entity.getRunId(),
                entity.getRole(),
                entity.getSenderName(),
                entity.getContent(),
                entity.getReasoningContent(),
                parseToolCalls(entity.getToolCallsJson()),
                entity.getToolCallId(),
                entity.getToolName(),
                Boolean.TRUE.equals(entity.getIsToolError()),
                entity.getCreatedAt()
        );
    }

    private List<ToolCall> parseToolCalls(String json) {
        if (json == null || json.isBlank()) {
            return List.of();
        }
        try {
            List<ToolCall> parsed = objectMapper.readValue(json, new TypeReference<>() {});
            return parsed == null ? List.of() : parsed;
        } catch (RuntimeException ex) {
            return List.of();
        }
    }
}
