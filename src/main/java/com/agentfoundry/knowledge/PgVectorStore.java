package com.agentfoundry.knowledge;

import org.springframework.stereotype.Repository;

import java.util.Arrays;
import java.util.List;

@Repository
public class PgVectorStore implements VectorStore {
    private final VectorMapper mapper;

    public PgVectorStore(VectorMapper mapper) {
        this.mapper = mapper;
    }

    @Override
    public void upsert(long baseId, long documentId, long version, long modelId, List<Point> points) {
        if (points.isEmpty()) return;
        int dimension = points.getFirst().values().length;
        List<VectorMapper.Row> rows = points.stream()
                .map(p -> new VectorMapper.Row(p.chunkId(), dimension, encode(p.values(), dimension)))
                .toList();
        mapper.upsert(baseId, documentId, version, modelId, rows);
    }

    @Override
    public void delete(long baseId, Long documentId, Long version, boolean keepVersion) {
        if (keepVersion && version == null) throw new IllegalArgumentException("需指定保留的版本");
        mapper.delete(baseId, documentId, version, keepVersion);
    }

    @Override
    public List<Match> search(Scope scope, float[] query, int topK, double minScore) {
        if (scope == null) return List.of();
        return mapper.search(scope, encode(query, scope.dimension()), topK, minScore);
    }

    @Override
    public List<Candidate> searchGroup(List<Scope> scopes, float[] query, int topK, double minScore) {
        if (scopes.isEmpty()) return List.of();
        var first = scopes.getFirst();
        if (scopes.stream().anyMatch(scope -> scope.modelId() != first.modelId()
                || scope.dimension() != first.dimension() || scope.documentId() != null)) {
            throw new IllegalArgumentException("批量检索须使用同一模型和维度，且范围为整库");
        }
        if (scopes.size() == 1) {
            return search(first, query, topK, minScore).stream()
                    .map(match -> new Candidate(first.baseId(), match.chunkId(), match.score())).toList();
        }
        return mapper.searchGroup(scopes, first.modelId(), first.dimension(), encode(query, first.dimension()),
                topK, minScore);
    }

    private static String encode(float[] values, int dimension) {
        if (values.length != dimension || dimension == 0) throw new IllegalArgumentException("向量维度不匹配");
        boolean nonZero = false;
        for (float value : values) {
            if (!Float.isFinite(value)) throw new IllegalArgumentException("向量包含非有限值");
            nonZero |= value != 0;
        }
        if (!nonZero) throw new IllegalArgumentException("余弦检索不能使用零向量");
        return Arrays.toString(values);
    }
}
