package com.agentfoundry.channel;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
interface ChannelInboxMapper {
    ChannelInboxEntity insert(@Param("row") ChannelInboxEntity row);
    int updateSenderName(@Param("channelId") long channelId, @Param("externalId") String externalId,
                         @Param("name") String name);
    int recordNotice(@Param("channelId") long channelId, @Param("externalId") String externalId,
                     @Param("status") String status, @Param("reason") String reason);
    ChannelInboxEntity findByExternalId(@Param("channelId") long channelId, @Param("externalId") String externalId);
    List<ChannelInboxEntity> list(@Param("channelId") long channelId, @Param("status") String status,
                                  @Param("limit") int limit, @Param("offset") long offset);
    long count(@Param("channelId") long channelId, @Param("status") String status);
    long countPendingSession(@Param("sessionKey") String sessionKey);
    List<ChannelInboxEntity> pending(@Param("channelId") long channelId, @Param("after") long after, @Param("limit") int limit);
    int expire(@Param("channelId") Long channelId);
    int ignorePending(@Param("channelId") long channelId);
    int queue(@Param("id") long id, @Param("agentId") long agentId);
    int attachRun(@Param("id") long id, @Param("runId") long runId);
    int processing(@Param("id") long id, @Param("runId") long runId);
    int finish(@Param("id") long id, @Param("status") String status, @Param("reason") String reason);
}
