package com.agentfoundry.session;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.time.LocalDateTime;
import java.util.List;

@Mapper
interface AgentRunMapper {

    record RunSessionKey(long runId, String sessionKey) {}

    List<AgentRunEntity> findAll(
            @Param("ownerUserId") long ownerUserId,
            @Param("agentId") Long agentId,
            @Param("channelId") Long channelId,
            @Param("status") String status,
            @Param("sourceType") String sourceType,
            @Param("existingChannelIds") List<Long> existingChannelIds,
            @Param("limit") int limit,
            @Param("offset") long offset,
            @Param("beforeId") Long beforeId
    );

    long countAll(
            @Param("ownerUserId") long ownerUserId,
            @Param("agentId") Long agentId,
            @Param("channelId") Long channelId,
            @Param("status") String status,
            @Param("sourceType") String sourceType,
            @Param("existingChannelIds") List<Long> existingChannelIds
    );

    AgentRunEntity findVisibleById(
            @Param("id") Long id,
            @Param("ownerUserId") long ownerUserId,
            @Param("existingChannelIds") List<Long> existingChannelIds
    );

    List<RunSessionKey> findSessionKeysByRunIds(@Param("runIds") List<Long> runIds);

    int insert(AgentRunEntity entity);

    int failInterrupted();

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
