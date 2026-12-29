package com.agentfoundry.session;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.time.LocalDateTime;
import java.util.List;

@Mapper
interface ChatSessionMapper {

    ChatSessionEntity findById(@Param("id") Long id);

    ChatSessionEntity findBySessionKey(@Param("sessionKey") String sessionKey);

    ChatSessionEntity findPlaygroundSession(@Param("sessionKey") String sessionKey,
                                             @Param("ownerUserId") long ownerUserId);

    Long lockOwned(@Param("sessionKey") String sessionKey, @Param("ownerUserId") long ownerUserId);

    boolean hasActiveRuns(@Param("sessionId") long sessionId);

    List<ChatSessionEntity> findPlaygroundSessions(
            @Param("ownerUserId") long ownerUserId,
            @Param("agentId") Long agentId,
            @Param("limit") int limit
    );

    int insert(ChatSessionEntity entity);

    int touchLastActive(@Param("id") Long id, @Param("lastActiveAt") LocalDateTime lastActiveAt);

    int updateTitle(@Param("id") Long id, @Param("title") String title);

    int deletePlaygroundSession(@Param("id") Long id, @Param("ownerUserId") long ownerUserId);
}
