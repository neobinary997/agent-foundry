package com.agentfoundry.llm;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
interface LlmModelMapper {

    List<ModelAdminService.Summary> findSummaries(
            @Param("providerId") Long providerId,
            @Param("keyword") String keyword,
            @Param("enabled") Boolean enabled,
            @Param("modelType") String modelType
    );

    List<LlmModelEntity> findAll(
            @Param("providerId") Long providerId,
            @Param("keyword") String keyword,
            @Param("enabled") Boolean enabled,
            @Param("modelType") String modelType
    );

    List<Long> findIdsByDisplayName(@Param("keyword") String lowerKeyword);

    LlmModelEntity findById(@Param("id") Long id);

    List<LlmModelEntity> findByIds(@Param("ids") List<Long> ids);

    LlmModelEntity findByIdForUpdate(@Param("id") Long id);

    LlmModelEntity findByProviderAndCode(
            @Param("providerId") Long providerId,
            @Param("modelCode") String modelCode
    );

    long countByProviderId(@Param("providerId") Long providerId);

    List<Long> lockEmbeddingIdsByProvider(@Param("providerId") Long providerId);

    int insert(LlmModelEntity entity);

    int update(LlmModelEntity entity);

    int updateEnabled(@Param("id") Long id, @Param("enabled") boolean enabled);

    int deleteById(@Param("id") Long id);
}
