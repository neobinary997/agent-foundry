package com.agentfoundry.persistence.entity;

public record KnowledgeChunk(long id, int chunkIndex, String content, String location) {}
