package com.agentfoundry.persistence.mapper;

import com.agentfoundry.admin.dto.InboxView;
import org.apache.ibatis.annotations.Param;

import java.util.List;

public interface ChannelInboxMapper {
    int insert(@Param("row") InboxView row);
    int updateSenderName(@Param("channelId") long channelId, @Param("externalId") String externalId,
                         @Param("name") String name);
    int recordNotice(@Param("channelId") long channelId, @Param("externalId") String externalId,
                     @Param("status") String status, @Param("reason") String reason);
    InboxView findByExternalId(@Param("channelId") long channelId, @Param("externalId") String externalId);
    List<InboxView> list(@Param("channelId") long channelId, @Param("status") String status,
                         @Param("limit") int limit, @Param("offset") long offset);
    long count(@Param("channelId") long channelId, @Param("status") String status);
    long countPendingSession(@Param("sessionKey") String sessionKey);
    List<InboxView> pending(@Param("channelId") long channelId);
    int expire(@Param("channelId") Long channelId);
    int ignorePending(@Param("channelId") long channelId);
    int queue(@Param("id") long id, @Param("agentId") long agentId);
    int attachRun(@Param("id") long id, @Param("runId") long runId);
    int processing(@Param("id") long id, @Param("runId") long runId);
    int finish(@Param("id") long id, @Param("status") String status, @Param("reason") String reason);
}
