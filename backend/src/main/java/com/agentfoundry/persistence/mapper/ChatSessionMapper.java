package com.agentfoundry.persistence.mapper;

import com.agentfoundry.persistence.entity.ChatSessionEntity;
import org.apache.ibatis.annotations.Param;

import java.time.LocalDateTime;
import java.util.List;

public interface ChatSessionMapper {

    ChatSessionEntity findById(@Param("id") Long id);

    ChatSessionEntity findBySessionKey(@Param("sessionKey") String sessionKey);

    List<ChatSessionEntity> findPlaygroundSessions(
            @Param("agentId") Long agentId,
            @Param("limit") int limit
    );

    int insert(ChatSessionEntity entity);

    int touchLastActive(@Param("id") Long id, @Param("lastActiveAt") LocalDateTime lastActiveAt);

    int updateTitle(@Param("id") Long id, @Param("title") String title);

    int deleteById(@Param("id") Long id);
}
