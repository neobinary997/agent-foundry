package com.agentfoundry.persistence.mapper;

import com.agentfoundry.persistence.entity.ChannelEntity;
import org.apache.ibatis.annotations.Param;

import java.util.List;

public interface ChannelMapper {
    List<ChannelEntity> findAll(@Param("keyword") String keyword, @Param("enabled") Boolean enabled);
    ChannelEntity findById(@Param("id") Long id);
    ChannelEntity findByName(@Param("name") String name);
    List<ChannelEntity> findEnabled();
    int failInterruptedMessages();
    List<ChannelEntity> findByAgentId(@Param("agentId") Long agentId);
    int insert(ChannelEntity entity);
    int update(ChannelEntity entity);
    int updateEnabled(@Param("id") Long id, @Param("enabled") boolean enabled);
    int updateRuntime(@Param("id") Long id, @Param("runtimeStatus") String runtimeStatus,
                            @Param("lastError") String lastError);
    long countByAgentId(@Param("agentId") Long agentId);
    long countUnprocessed(@Param("id") Long id);
    int deleteById(@Param("id") Long id);
}
