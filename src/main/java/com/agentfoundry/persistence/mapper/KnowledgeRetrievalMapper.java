package com.agentfoundry.persistence.mapper;

import com.agentfoundry.knowledge.store.VectorStore;
import org.apache.ibatis.annotations.Param;

import java.util.List;

public interface KnowledgeRetrievalMapper {
    record Target(long baseId, long modelId, int dimension, long version) {}
    record Source(long chunkId, String baseName, long documentId, String documentName,
                  int chunkIndex, String location, String content) {}

    List<Target> targets(@Param("ids") List<Long> ids, @Param("agentId") Long agentId);
    List<Source> sources(@Param("scope") VectorStore.Scope scope, @Param("ids") List<Long> ids,
                         @Param("agentId") Long agentId);
}
