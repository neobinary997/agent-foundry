package com.agentfoundry.agent;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
interface AgentMcpBindingMapper {

    List<AgentMcpBindingEntity> findByAgentId(@Param("agentId") Long agentId);

    List<AgentMcpBindingEntity> findByAgentIds(@Param("agentIds") List<Long> agentIds);

    long countByMcpServerId(@Param("mcpServerId") Long mcpServerId);

    int insertBatch(@Param("rows") List<AgentMcpBindingEntity> rows);

    int deleteByAgentId(@Param("agentId") Long agentId);

    int deleteByMcpServerId(@Param("mcpServerId") Long mcpServerId);
}
