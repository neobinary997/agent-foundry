package com.agentfoundry.llm;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
interface LlmProviderMapper {

    List<ProviderAdminService.Summary> findSummaries(
            @Param("keyword") String keyword,
            @Param("protocol") String protocol,
            @Param("enabled") Boolean enabled
    );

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
