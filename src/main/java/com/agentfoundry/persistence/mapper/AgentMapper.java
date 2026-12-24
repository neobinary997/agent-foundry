package com.agentfoundry.persistence.mapper;

import com.agentfoundry.persistence.entity.AgentEntity;
import org.apache.ibatis.annotations.Param;

import java.util.List;

public interface AgentMapper {

    List<AgentEntity> findAll(
            @Param("keyword") String keyword,
            @Param("enabled") Boolean enabled
    );

    AgentEntity findById(@Param("id") Long id);

    AgentEntity findByName(@Param("name") String name);

    long countByModelId(@Param("modelId") Long modelId);

    int insert(AgentEntity entity);

    int update(AgentEntity entity);

    int updateEnabled(@Param("id") Long id, @Param("enabled") boolean enabled);

    List<Long> lockKnowledgeBases(@Param("id") Long id, @Param("ids") List<Long> ids);

    int deleteKnowledgeBindings(@Param("id") Long id);

    int insertKnowledgeBindings(@Param("id") Long id, @Param("ids") List<Long> ids);

    int deleteById(@Param("id") Long id);
}
