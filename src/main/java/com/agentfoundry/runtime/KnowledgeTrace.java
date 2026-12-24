package com.agentfoundry.runtime;

import com.agentfoundry.knowledge.retrieval.KnowledgeHit;

import java.util.List;

public record KnowledgeTrace(String status, long durationMs, List<Source> hits) {
    public record Source(long knowledgeBaseId, long documentId, long chunkId, double score) {
        static Source from(KnowledgeHit hit) {
            return new Source(hit.knowledgeBaseId(), hit.documentId(), hit.chunkId(), hit.score());
        }
    }
}
