package com.agentfoundry.knowledge;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
interface KnowledgeMapper {
    List<KnowledgeBase> list(@Param("keyword") String keyword, @Param("enabled") Boolean enabled);
    KnowledgeBase base(@Param("id") long id, @Param("lock") boolean lock);
    Long lockBase(@Param("id") long id);
    KnowledgeProgress.State state(@Param("id") long id);
    List<KnowledgeProgress.Task> progress(@Param("baseId") long baseId, @Param("ids") List<Long> ids);
    long countDocuments(@Param("id") long id);
    long countModelReferences(@Param("modelId") long modelId);
    List<Long> lockBindableBases(@Param("ids") List<Long> ids, @Param("keepIds") List<Long> keepIds);
    long insert(@Param("name") String name, @Param("description") String description, @Param("model") long model,
                @Param("chunk") ChunkingSnapshot chunk, @Param("enabled") boolean enabled);
    int configureEmpty(@Param("id") long id, @Param("model") long model, @Param("chunk") ChunkingSnapshot chunk);
    void update(@Param("id") long id, @Param("name") String name, @Param("description") String description,
                @Param("enabled") boolean enabled);
    void toggle(@Param("id") long id, @Param("enabled") boolean enabled);
    void startRebuild(@Param("id") long id, @Param("model") long model);
    void deleteBase(@Param("id") long id);
    long insertDocument(@Param("baseId") long baseId, @Param("name") String name, @Param("format") String format,
                        @Param("size") long size, @Param("key") String key, @Param("sourceId") String sourceId);
    KnowledgeIndexMapper.Source previewSource(@Param("baseId") long baseId, @Param("docId") long docId);
    List<KnowledgeDocument> documents(@Param("baseId") long baseId, @Param("docId") Long docId,
                                      @Param("offset") long offset, @Param("limit") int limit);
    List<KnowledgeChunk> chunks(@Param("baseId") long baseId, @Param("docId") long docId,
                                @Param("offset") long offset, @Param("limit") int limit);
    void enqueueFileDeletion(@Param("baseId") long baseId, @Param("docId") Long docId);
    void deleteDocuments(@Param("baseId") long baseId, @Param("docId") Long docId);
}
