package com.agentfoundry.persistence.mapper;

import com.agentfoundry.knowledge.store.VectorStore;
import org.apache.ibatis.annotations.Param;

import java.util.List;

public interface VectorMapper {
    record Row(long chunkId, int dimension, String value) {}

    void upsert(@Param("baseId") long baseId, @Param("documentId") long documentId, @Param("version") long version,
                @Param("modelId") long modelId, @Param("rows") List<Row> rows);
    void delete(@Param("baseId") long baseId, @Param("documentId") Long documentId,
                @Param("version") Long version, @Param("keepVersion") boolean keepVersion);
    List<VectorStore.Match> search(@Param("scope") VectorStore.Scope scope, @Param("query") String query,
                                   @Param("topK") int topK, @Param("minScore") double minScore);
}
