package com.agentfoundry.agent;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
interface AgentMapper {

    record KnowledgeBinding(long baseId, String agentName) {}

    List<AgentEntity> findAll(
            @Param("enabled") Boolean enabled
    );

    AgentEntity findById(@Param("id") Long id);

    List<AgentEntity> findByIds(@Param("ids") List<Long> ids);

    AgentEntity findByName(@Param("name") String name);

    long countByModelId(@Param("modelId") Long modelId);

    int insert(AgentEntity entity);

    int update(AgentEntity entity);

    int updateEnabled(@Param("id") Long id, @Param("enabled") boolean enabled);

    List<Long> findBoundKnowledgeBaseIds(@Param("agentId") long agentId);

    List<Long> findActiveBoundKnowledgeBaseIds(@Param("agentId") long agentId, @Param("baseIds") List<Long> baseIds);

    List<KnowledgeBinding> findKnowledgeBindings(@Param("baseIds") List<Long> baseIds);

    int deleteKnowledgeBindings(@Param("id") Long id);

    int insertKnowledgeBindings(@Param("id") Long id, @Param("ids") List<Long> ids);

    int deleteById(@Param("id") Long id);
}
