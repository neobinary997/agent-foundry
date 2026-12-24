package com.agentfoundry.knowledge.retrieval;

public record KnowledgeHit(
        long knowledgeBaseId, String knowledgeBaseName, long documentId, String documentName,
        long chunkId, int chunkIndex, String location, String content, double score
) {}
