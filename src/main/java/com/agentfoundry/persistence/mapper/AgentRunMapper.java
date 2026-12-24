package com.agentfoundry.persistence.mapper;

import com.agentfoundry.persistence.entity.AgentRunEntity;
import org.apache.ibatis.annotations.Param;

import java.time.LocalDateTime;
import java.util.List;

public interface AgentRunMapper {

    List<AgentRunEntity> findAll(
            @Param("ownerUserId") long ownerUserId,
            @Param("agentId") Long agentId,
            @Param("channelId") Long channelId,
            @Param("status") String status,
            @Param("sourceType") String sourceType,
            @Param("limit") int limit,
            @Param("offset") int offset
    );

    long countAll(
            @Param("ownerUserId") long ownerUserId,
            @Param("agentId") Long agentId,
            @Param("channelId") Long channelId,
            @Param("status") String status,
            @Param("sourceType") String sourceType
    );

    AgentRunEntity findVisibleById(@Param("id") Long id, @Param("ownerUserId") long ownerUserId);

    int insert(AgentRunEntity entity);

    int updateRunning(
            @Param("id") Long id,
            @Param("triggerMsgId") Long triggerMsgId,
            @Param("modelId") Long modelId,
            @Param("startedAt") LocalDateTime startedAt
    );

    int updateKnowledge(@Param("id") long id, @Param("json") String json);

    String findKnowledge(@Param("id") long id);

    int updateFinished(
            @Param("id") Long id,
            @Param("status") String status,
            @Param("stepsCount") int stepsCount,
            @Param("toolCallsCount") int toolCallsCount,
            @Param("promptTokens") int promptTokens,
            @Param("completionTokens") int completionTokens,
            @Param("errorMessage") String errorMessage,
            @Param("finishedAt") LocalDateTime finishedAt,
            @Param("durationMs") Long durationMs
    );
}
