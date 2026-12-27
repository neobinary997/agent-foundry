package com.agentfoundry.session;

import com.agentfoundry.agent.AgentDirectory;
import com.agentfoundry.agent.AgentSummary;
import com.agentfoundry.common.api.PageResult;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.ModelSummary;
import com.agentfoundry.runtime.KnowledgeTrace;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;
import java.util.Objects;

@Service
public class AgentRunAdminService {

    private final AgentRunMapper agentRunMapper;
    private final ChatMessageMapper chatMessageMapper;
    private final AgentDirectory agentDirectory;
    private final LlmModelDirectory modelDirectory;
    private final ChannelExistenceLookup channelLookup;
    private final ObjectMapper objectMapper;

    @Autowired
    public AgentRunAdminService(
            AgentRunMapper agentRunMapper,
            ChatMessageMapper chatMessageMapper,
            @Autowired(required = false) AgentDirectory agentDirectory,
            @Autowired(required = false) LlmModelDirectory modelDirectory,
            @Autowired(required = false) ChannelExistenceLookup channelLookup,
            ObjectMapper objectMapper
    ) {
        this.agentRunMapper = agentRunMapper;
        this.chatMessageMapper = chatMessageMapper;
        this.agentDirectory = agentDirectory;
        this.modelDirectory = modelDirectory;
        this.channelLookup = channelLookup;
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
        List<Long> existingChannels = existingChannels();

        long total = agentRunMapper.countAll(ownerUserId, agentId, channelId, normalizedStatus, normalizedSource, existingChannels);
        List<AgentRunEntity> rows = agentRunMapper
                .findAll(ownerUserId, agentId, channelId, normalizedStatus, normalizedSource, existingChannels, safeSize, offset);
        List<AgentRunView> items = toViews(rows);
        return new PageResult<>(items, total, safePage, safeSize);
    }

    @Transactional(readOnly = true)
    public AgentRunDetailView getDetail(Long id, long ownerUserId) {
        AgentRunEntity run = agentRunMapper.findVisibleById(id, ownerUserId, existingChannels());
        if (run == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "运行记录不存在: id=" + id);
        }
        List<ChatMessageView> messages = chatMessageMapper.findByRunId(id, run.getSessionId()).stream()
                .map(this::toMessageView)
                .toList();
        String trace = agentRunMapper.findKnowledge(id);
        AgentRunView view = toViews(List.of(run)).getFirst();
        return new AgentRunDetailView(view, messages,
                trace == null ? null : objectMapper.readValue(trace, KnowledgeTrace.class));
    }

    ChatMessageView toMessageView(ChatMessageEntity entity) {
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

    private List<AgentRunView> toViews(List<AgentRunEntity> rows) {
        if (rows == null || rows.isEmpty()) {
            return List.of();
        }
        List<Long> agentIds = rows.stream().map(AgentRunEntity::getAgentId).filter(Objects::nonNull).distinct().toList();
        List<Long> modelIds = rows.stream().map(AgentRunEntity::getModelId).filter(Objects::nonNull).distinct().toList();
        Map<Long, AgentSummary> agents = agentDirectory == null || agentIds.isEmpty()
                ? Map.of() : agentDirectory.findSummariesByIds(agentIds);
        Map<Long, ModelSummary> models = modelDirectory == null || modelIds.isEmpty()
                ? Map.of() : modelDirectory.findModelsByIds(modelIds);
        return rows.stream()
                .map(r -> AgentRunView.from(
                        r,
                        r.getAgentId() != null ? agents.get(r.getAgentId()) : null,
                        r.getModelId() != null ? models.get(r.getModelId()) : null))
                .toList();
    }

    private List<Long> existingChannels() {
        return channelLookup == null ? List.of() : channelLookup.findExistingChannelIds();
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
