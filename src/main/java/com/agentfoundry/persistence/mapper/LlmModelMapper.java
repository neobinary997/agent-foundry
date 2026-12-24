package com.agentfoundry.persistence.mapper;

import com.agentfoundry.persistence.entity.LlmModelEntity;
import org.apache.ibatis.annotations.Param;

import java.util.List;

public interface LlmModelMapper {

    List<LlmModelEntity> findAll(
            @Param("providerId") Long providerId,
            @Param("keyword") String keyword,
            @Param("enabled") Boolean enabled,
            @Param("modelType") String modelType
    );

    LlmModelEntity findById(@Param("id") Long id);

    LlmModelEntity findByIdForUpdate(@Param("id") Long id);

    LlmModelEntity findByProviderAndCode(
            @Param("providerId") Long providerId,
            @Param("modelCode") String modelCode
    );

    long countByProviderId(@Param("providerId") Long providerId);

    long countKnowledgeReferences(@Param("id") Long id);

    List<Long> lockEmbeddingIdsByProvider(@Param("providerId") Long providerId);

    int insert(LlmModelEntity entity);

    int update(LlmModelEntity entity);

    int updateEnabled(@Param("id") Long id, @Param("enabled") boolean enabled);

    int deleteById(@Param("id") Long id);
}
