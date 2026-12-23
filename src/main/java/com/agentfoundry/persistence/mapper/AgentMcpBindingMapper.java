package com.agentfoundry.persistence.mapper;

import com.agentfoundry.persistence.entity.AgentMcpBindingEntity;
import org.apache.ibatis.annotations.Param;

import java.util.List;

public interface AgentMcpBindingMapper {

    List<AgentMcpBindingEntity> findByAgentId(@Param("agentId") Long agentId);

    List<AgentMcpBindingEntity> findByAgentIds(@Param("agentIds") List<Long> agentIds);

    long countByMcpServerId(@Param("mcpServerId") Long mcpServerId);

    int insert(AgentMcpBindingEntity entity);

    int deleteByAgentId(@Param("agentId") Long agentId);

    int deleteByMcpServerId(@Param("mcpServerId") Long mcpServerId);
}
