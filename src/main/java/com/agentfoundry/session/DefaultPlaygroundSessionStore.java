package com.agentfoundry.session;

import com.agentfoundry.agent.AgentDirectory;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.annotation.Isolation;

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
    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public PlaygroundHistory history(long ownerUserId, String sessionKey, int limit, Long beforeId, Long afterId) {
        var session = requirePlaygroundSession(sessionKey, ownerUserId);
        if (limit < 1 || limit > 50 || (beforeId != null && afterId != null)
                || (beforeId != null && beforeId <= 0) || (afterId != null && afterId <= 0)) {
            throw new BizException(ErrorCode.BAD_REQUEST, "历史窗口或游标无效");
        }
        long id = session.getId();
        Long cursor = beforeId != null ? beforeId : afterId;
        boolean reset = cursor != null && !messageMapper.hasCursor(id, ownerUserId, cursor, beforeId != null);
        if (reset) {
            beforeId = null;
            afterId = null;
        }
        var starts = messageMapper.turnStarts(id, ownerUserId, beforeId, afterId, limit + 1);
        boolean more = starts.size() > limit;
        if (afterId == null && starts.isEmpty()) return new PlaygroundHistory(List.of(), false, reset);
        // The same snapshot covers both queries. A partial turn may have gained results but no new USER.
        long first = afterId == null ? starts.get(Math.min(limit, starts.size()) - 1) : afterId + 1;
        Long end = afterId != null && more ? starts.get(limit) : beforeId;
        var rows = messageMapper.historyRange(id, ownerUserId, first, end);
        return new PlaygroundHistory(rows.stream().map(runAdminService::toMessageView).toList(), more, reset);
    }

    private long lockForRemoval(String sessionKey, long ownerUserId) {
        Long id = sessionMapper.lockOwned(sessionKey.trim(), ownerUserId);
        if (id == null) throw new BizException(ErrorCode.NOT_FOUND, "Playground 会话不存在");
        if (sessionMapper.hasActiveRuns(id)) {
            throw new BizException(ErrorCode.CONFLICT, "会话尚有任务，请先停止并等待执行结束");
        }
        return id;
    }

    @Override
    @Transactional
    public void clearMessages(long ownerUserId, String sessionKey) {
        long id = lockForRemoval(sessionKey, ownerUserId);
        messageMapper.deleteBySessionId(id, ownerUserId);
    }

    @Override
    @Transactional
    public void deleteSession(long ownerUserId, String sessionKey) {
        long id = lockForRemoval(sessionKey, ownerUserId);
        messageMapper.deleteBySessionId(id, ownerUserId);
        // 删除后只剩 Run 自身的归属，不能让原来冲突的记录因此变得可见。
        if (sessionMapper.deletePlaygroundSession(id, ownerUserId) != 1) {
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
