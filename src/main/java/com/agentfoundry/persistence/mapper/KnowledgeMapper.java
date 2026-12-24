package com.agentfoundry.persistence.mapper;

import com.agentfoundry.persistence.entity.ChunkingSnapshot;
import com.agentfoundry.persistence.entity.KnowledgeBase;
import com.agentfoundry.persistence.entity.KnowledgeChunk;
import com.agentfoundry.persistence.entity.KnowledgeDocument;
import org.apache.ibatis.annotations.Param;

import java.util.List;

public interface KnowledgeMapper {
    record Binding(long baseId, String agentName) {}

    List<KnowledgeBase> list(@Param("keyword") String keyword, @Param("enabled") Boolean enabled);
    KnowledgeBase base(@Param("id") long id, @Param("lock") boolean lock);
    long countDocuments(@Param("id") long id);
    List<Binding> bindings(@Param("baseId") Long baseId);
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
    List<KnowledgeDocument> documents(@Param("baseId") long baseId, @Param("docId") Long docId);
    List<KnowledgeChunk> chunks(@Param("baseId") long baseId, @Param("docId") long docId,
                                @Param("offset") long offset, @Param("limit") int limit);
    void enqueueFileDeletion(@Param("baseId") long baseId, @Param("docId") Long docId);
    void deleteDocuments(@Param("baseId") long baseId, @Param("docId") Long docId);
}
