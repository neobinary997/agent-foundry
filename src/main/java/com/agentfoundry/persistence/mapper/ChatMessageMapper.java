package com.agentfoundry.persistence.mapper;

import com.agentfoundry.persistence.entity.ChatMessageEntity;
import org.apache.ibatis.annotations.Param;

import java.util.List;

public interface ChatMessageMapper {

    List<ChatMessageEntity> findRecentBySessionId(
            @Param("sessionId") Long sessionId,
            @Param("limit") int limit,
            @Param("ownerUserId") Long ownerUserId
    );

    List<ChatMessageEntity> findBySessionId(@Param("sessionId") Long sessionId, @Param("ownerUserId") long ownerUserId);

    List<ChatMessageEntity> findByRunId(@Param("runId") Long runId, @Param("sessionId") Long sessionId);

    int insert(ChatMessageEntity entity);

    int deleteBySessionId(@Param("sessionId") Long sessionId, @Param("ownerUserId") long ownerUserId);
}
