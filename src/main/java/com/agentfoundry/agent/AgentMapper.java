package com.agentfoundry.agent;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
interface AgentMapper {

    record SummaryRow(long id, String name, String description, boolean enabled, Long modelId,
                      int knowledgeCount, int mcpCount, int maxSteps, int historyWindowSize) {}

    List<SummaryRow> findSummaries(@Param("enabled") Boolean enabled, @Param("keyword") String keyword,
                                   @Param("modelIds") List<Long> modelIds);

    List<AgentEntity> findPage(@Param("enabled") Boolean enabled, @Param("keyword") String keyword,
                               @Param("modelIds") List<Long> modelIds, @Param("limit") int limit,
                               @Param("offset") long offset);

    long countFiltered(@Param("enabled") Boolean enabled, @Param("keyword") String keyword,
                       @Param("modelIds") List<Long> modelIds);

    record KnowledgeBinding(long baseId, String agentName) {}

    List<AgentEntity> findAll(
            @Param("enabled") Boolean enabled
    );

    Long lockForBinding(@Param("id") long id);

    AgentEntity findById(@Param("id") Long id);

    List<AgentSummary> findSummariesByIds(@Param("ids") List<Long> ids);

    AgentEntity findByName(@Param("name") String name);

    long countByModelId(@Param("modelId") Long modelId);

    int insert(AgentEntity entity);

    int update(AgentEntity entity);

    int updateEnabled(@Param("id") Long id, @Param("enabled") boolean enabled);

    List<Long> findBoundKnowledgeBaseIds(@Param("agentId") long agentId);

    List<Long> findActiveBoundKnowledgeBaseIds(@Param("agentId") long agentId, @Param("baseIds") List<Long> baseIds);

    List<KnowledgeBinding> findKnowledgeBindings(@Param("baseIds") List<Long> baseIds);

    int deleteBindingsByKnowledgeBaseId(@Param("baseId") long baseId);

    int deleteKnowledgeBindings(@Param("id") Long id);

    int insertKnowledgeBindings(@Param("id") Long id, @Param("ids") List<Long> ids);

    long countSkillBindings(long skillId);
    boolean hasActiveSkill(long agentId, long skillId);
    void detachSkill(long skillId);
    void deleteSkills(long agentId);
    void insertSkills(long agentId, List<Long> ids);

    int deleteById(@Param("id") Long id);
}
