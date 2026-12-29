package com.agentfoundry.knowledge;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.util.List;

@Mapper
interface KnowledgeRetrievalMapper {
    record Target(long baseId, long modelId, long version) {}
    record Reference(long baseId, long version, long chunkId) {}
    record Source(long chunkId, String baseName, long documentId, String documentName,
                  int chunkIndex, String location, String content) {}

    List<Target> targets(@Param("ids") List<Long> ids);
    List<Source> sources(@Param("modelId") long modelId, @Param("references") List<Reference> references);
}
