package com.agentfoundry.knowledge;

import java.util.List;

public interface VectorStore {
    record Point(long chunkId, float[] values) {}
    record Scope(long baseId, long modelId, int dimension, long activeVersion, Long documentId) {}
    record Match(long chunkId, double score) {}
    record Candidate(long baseId, long chunkId, double score) {}

    void upsert(long baseId, long documentId, long version, long modelId, List<Point> points);

    /** A null document selects the entire base. A null version selects all versions. */
    void delete(long baseId, Long documentId, Long version, boolean keepVersion);

    List<Match> search(Scope scope, float[] query, int topK, double minScore);

    /** Same model and dimension, with a separate Top K for each base. */
    List<Candidate> searchGroup(List<Scope> scopes, float[] query, int topK, double minScore);
}
