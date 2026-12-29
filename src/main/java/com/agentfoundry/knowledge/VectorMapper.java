package com.agentfoundry.knowledge;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
interface VectorMapper {
    record Row(long chunkId, int dimension, String value) {}

    void upsert(@Param("baseId") long baseId, @Param("documentId") long documentId, @Param("version") long version,
                @Param("modelId") long modelId, @Param("rows") List<Row> rows);
    void delete(@Param("baseId") long baseId, @Param("documentId") Long documentId,
                @Param("version") Long version, @Param("keepVersion") boolean keepVersion);
    List<VectorStore.Match> search(@Param("scope") VectorStore.Scope scope, @Param("query") String query,
                                   @Param("topK") int topK, @Param("minScore") double minScore);
    List<VectorStore.Candidate> searchGroup(@Param("scopes") List<VectorStore.Scope> scopes,
                                           @Param("modelId") long modelId, @Param("dimension") int dimension,
                                           @Param("query") String query, @Param("topK") int topK,
                                           @Param("minScore") double minScore);
}
