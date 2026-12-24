package com.agentfoundry.knowledge.store;

import com.agentfoundry.persistence.mapper.VectorMapper;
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
