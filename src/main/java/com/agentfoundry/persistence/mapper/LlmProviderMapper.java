package com.agentfoundry.persistence.mapper;

import com.agentfoundry.persistence.entity.LlmProviderEntity;
import org.apache.ibatis.annotations.Param;

import java.util.List;

public interface LlmProviderMapper {

    List<LlmProviderEntity> findAll(
            @Param("keyword") String keyword,
            @Param("protocol") String protocol,
            @Param("enabled") Boolean enabled
    );

    LlmProviderEntity findById(@Param("id") Long id);

    LlmProviderEntity findByIdForUpdate(@Param("id") Long id);

    LlmProviderEntity findByName(@Param("name") String name);

    int insert(LlmProviderEntity entity);

    int update(LlmProviderEntity entity);

    int updateEnabled(@Param("id") Long id, @Param("enabled") boolean enabled);

    int deleteById(@Param("id") Long id);
}
