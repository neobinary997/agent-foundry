package com.agentfoundry.session;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
interface ChatMessageMapper {

    record HistoryRow(Long runId, String role, String senderName, String content, String toolCallsJson,
                      String toolCallId, String toolName, boolean toolError) {}

    List<HistoryRow> findRecentTurns(
            @Param("sessionId") Long sessionId,
            @Param("limit") int limit,
            @Param("ownerUserId") Long ownerUserId
    );

    boolean hasCursor(@Param("sessionId") long sessionId, @Param("ownerUserId") long ownerUserId,
                      @Param("cursor") long cursor, @Param("turnStart") boolean turnStart);

    List<Long> turnStarts(@Param("sessionId") long sessionId, @Param("ownerUserId") long ownerUserId,
                          @Param("beforeId") Long beforeId, @Param("afterId") Long afterId, @Param("limit") int limit);

    List<ChatMessageEntity> historyRange(@Param("sessionId") long sessionId, @Param("ownerUserId") long ownerUserId,
                                         @Param("first") long first, @Param("end") Long end);

    List<ChatMessageEntity> findByRunId(@Param("runId") Long runId, @Param("sessionId") Long sessionId);

    int insert(ChatMessageEntity entity);

    int deleteBySessionId(@Param("sessionId") Long sessionId, @Param("ownerUserId") long ownerUserId);
}
