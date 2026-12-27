package com.agentfoundry.session;

import com.agentfoundry.agent.AgentDirectory;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.List;

@Service
class DefaultPlaygroundSessionStore implements PlaygroundSessionStore {

    private final AgentDirectory agentDirectory;
    private final ChatSessionMapper sessionMapper;
    private final ChatMessageMapper messageMapper;
    private final AgentRunAdminService runAdminService;

    DefaultPlaygroundSessionStore(
            AgentDirectory agentDirectory,
            ChatSessionMapper sessionMapper,
            ChatMessageMapper messageMapper,
            AgentRunAdminService runAdminService
    ) {
        this.agentDirectory = agentDirectory;
        this.sessionMapper = sessionMapper;
        this.messageMapper = messageMapper;
        this.runAdminService = runAdminService;
    }

    @Override
    public List<PlaygroundSessionSummary> listSessions(long ownerUserId, Long agentId, int limit) {
        int safeLimit = Math.min(50, Math.max(1, limit));
        return sessionMapper.findPlaygroundSessions(ownerUserId, agentId, safeLimit).stream()
                .map(DefaultPlaygroundSessionStore::toSummary)
                .toList();
    }

    @Override
    @Transactional
    public PlaygroundSessionSummary createSession(long ownerUserId, long agentId, String title) {
        if (!agentDirectory.exists(agentId)) {
            throw new BizException(ErrorCode.NOT_FOUND, "Agent 不存在: id=" + agentId);
        }
        String sessionKey = InboundMessage.newPlaygroundKey(agentId);
        ChatSessionEntity entity = new ChatSessionEntity();
        entity.setSessionKey(sessionKey);
        entity.setSourceType(SessionSourceType.PLAYGROUND.name());
        entity.setAgentId(agentId);
        entity.setOwnerUserId(ownerUserId);
        entity.setChatType(ChatType.PLAYGROUND.name());
        entity.setTitle(title != null && !title.isBlank() ? title.trim() : null);
        entity.setLastActiveAt(LocalDateTime.now(ZoneOffset.UTC));
        sessionMapper.insert(entity);
        return toSummary(entity);
    }

    @Override
    public List<ChatMessageView> listMessages(long ownerUserId, String sessionKey) {
        ChatSessionEntity session = requirePlaygroundSession(sessionKey, ownerUserId);
        return messageMapper.findBySessionId(session.getId(), ownerUserId).stream()
                .map(runAdminService::toMessageView)
                .toList();
    }

    @Override
    @Transactional
    public void clearMessages(long ownerUserId, String sessionKey) {
        ChatSessionEntity session = requirePlaygroundSession(sessionKey, ownerUserId);
        messageMapper.deleteBySessionId(session.getId(), ownerUserId);
    }

    @Override
    @Transactional
    public void deleteSession(long ownerUserId, String sessionKey) {
        ChatSessionEntity session = requirePlaygroundSession(sessionKey, ownerUserId);
        messageMapper.deleteBySessionId(session.getId(), ownerUserId);
        // 删除后只剩 Run 自身的归属，不能让原来冲突的记录因此变得可见。
        if (sessionMapper.deletePlaygroundSession(session.getId(), ownerUserId) != 1) {
            throw new BizException(ErrorCode.CONFLICT, "会话已变更或运行记录归属不一致，无法删除");
        }
    }

    private ChatSessionEntity requirePlaygroundSession(String sessionKey, long ownerUserId) {
        if (sessionKey == null || sessionKey.isBlank()) {
            throw new BizException(ErrorCode.BAD_REQUEST, "sessionKey 不能为空");
        }
        ChatSessionEntity session = sessionMapper.findPlaygroundSession(sessionKey.trim(), ownerUserId);
        if (session == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "Playground 会话不存在");
        }
        return session;
    }

    private static PlaygroundSessionSummary toSummary(ChatSessionEntity entity) {
        return new PlaygroundSessionSummary(
                entity.getId(),
                entity.getSessionKey(),
                entity.getAgentId(),
                entity.getTitle(),
                entity.getLastActiveAt(),
                entity.getCreatedAt()
        );
    }
}
