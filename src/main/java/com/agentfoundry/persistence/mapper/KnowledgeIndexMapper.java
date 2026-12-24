package com.agentfoundry.persistence.mapper;

import com.agentfoundry.knowledge.document.DocumentChunk;
import com.agentfoundry.persistence.entity.ChunkingSnapshot;
import com.agentfoundry.persistence.entity.KnowledgeIndexJob;
import org.apache.ibatis.annotations.Param;

import java.util.List;

public interface KnowledgeIndexMapper {
    record Source(long documentId, String sourceId, String sourceVersion, java.time.LocalDateTime sourceUpdatedAt,
                  String storageKey, String fileName) {}
    record InsertedChunk(long id, int chunkIndex) {}

    boolean hasWork(@Param("baseId") long baseId);
    long enqueue(@Param("baseId") long baseId, @Param("docId") Long docId, @Param("model") long model,
                 @Param("chunk") ChunkingSnapshot chunk, @Param("limit") int maxInputTokens);
    void linkJob(@Param("baseId") long baseId, @Param("docId") long docId, @Param("id") long id);
    void recover();
    KnowledgeIndexJob claim();
    List<Source> sources(KnowledgeIndexJob job);
    boolean running(@Param("id") long id);
    List<InsertedChunk> insertChunks(@Param("job") KnowledgeIndexJob job, @Param("docId") long docId,
                                     @Param("start") int start, @Param("chunks") List<DocumentChunk> chunks);
    void progress(@Param("id") long id, @Param("progress") int progress);
    void publishDocuments(KnowledgeIndexJob job);
    void finish(@Param("id") long id, @Param("error") String error);
    void finishRebuild(@Param("job") KnowledgeIndexJob job, @Param("error") String error);
    void deleteChunks(@Param("baseId") long baseId, @Param("docId") Long docId,
                      @Param("version") Long version, @Param("except") boolean except);
    void deleteJobs(@Param("baseId") long baseId, @Param("docId") Long docId);
    void finishCleanup(@Param("id") long id);
    void retryCleanup(@Param("id") long id);
}
