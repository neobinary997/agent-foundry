package com.agentfoundry.knowledge.retrieval;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.knowledge.EmbeddingService;
import com.agentfoundry.knowledge.store.VectorStore;
import com.agentfoundry.persistence.mapper.KnowledgeRetrievalMapper;
import com.agentfoundry.persistence.mapper.KnowledgeRetrievalMapper.Source;
import com.agentfoundry.persistence.mapper.KnowledgeRetrievalMapper.Target;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CancellationException;
import java.util.function.Function;
import java.util.stream.Collectors;

@Service
public class KnowledgeRetrievalService {
    private final KnowledgeRetrievalMapper mapper;
    private final VectorStore vectors;
    private final EmbeddingService embeddings;

    public KnowledgeRetrievalService(KnowledgeRetrievalMapper mapper, VectorStore vectors, EmbeddingService embeddings) {
        this.mapper = mapper;
        this.vectors = vectors;
        this.embeddings = embeddings;
    }

    public List<KnowledgeHit> search(List<Long> baseIds, String query, int topK, double minScore, int maxChars,
                                     CancellationToken token) {
        return search(null, baseIds, query, topK, minScore, maxChars, token);
    }

    /** 工具在本轮跨次去重后按剩余字数裁剪，避免重复命中抢占正文预算。 */
    public List<KnowledgeHit> searchForAgent(long agentId, List<Long> baseIds, String query, int topK,
                                             double minScore, CancellationToken token) {
        return search(agentId, baseIds, query, topK, minScore, Integer.MAX_VALUE, token);
    }

    private List<KnowledgeHit> search(Long agentId, List<Long> baseIds, String query, int topK, double minScore,
                                      int maxChars, CancellationToken token) {
        if (baseIds == null || baseIds.isEmpty() || query.isBlank()) return List.of();
        checkCancelled(token);
        var groups = mapper.targets(baseIds, agentId).stream()
                .collect(Collectors.groupingBy(Target::modelId, LinkedHashMap::new, Collectors.toList()));
        List<List<KnowledgeHit>> ranked = new ArrayList<>();
        for (var group : groups.entrySet()) {
            checkCancelled(token);
            float[] vector = embeddings.embed(group.getKey(), List.of(query), token, 15).getFirst();
            List<KnowledgeHit> hits = new ArrayList<>();
            for (Target target : group.getValue()) {
                checkCancelled(token);
                var scope = new VectorStore.Scope(target.baseId(), target.modelId(), target.dimension(), target.version(), null);
                List<VectorStore.Match> matches = vectors.search(scope, vector, topK, minScore);
                checkCancelled(token);
                if (matches.isEmpty()) continue;
                // 重新检查归属和当前版本。命中后已被移除或替换的片段直接舍弃。
                var chunkIds = matches.stream().map(VectorStore.Match::chunkId).toList();
                Map<Long, Source> sources = mapper.sources(scope, chunkIds, agentId)
                        .stream().collect(Collectors.toMap(Source::chunkId, Function.identity()));
                for (var match : matches) {
                    Source s = sources.get(match.chunkId());
                    if (s != null) hits.add(new KnowledgeHit(target.baseId(), s.baseName(), s.documentId(),
                            s.documentName(), s.chunkId(), s.chunkIndex(), s.location(), s.content(), match.score()));
                }
            }
            hits.sort(Comparator.comparingDouble(KnowledgeHit::score).reversed());
            ranked.add(hits);
        }
        checkCancelled(token);
        return merge(ranked, topK, maxChars);
    }

    // 不同模型的相似度分布无法直接比较。按各自排名轮流取片段，统一限制条数与 Unicode 字符总量。
    static List<KnowledgeHit> merge(List<List<KnowledgeHit>> groups, int topK, int remaining) {
        List<KnowledgeHit> selected = new ArrayList<>();
        var seen = new HashSet<String>();
        int maxRank = groups.stream().mapToInt(List::size).max().orElse(0);
        for (int rank = 0; rank < maxRank; rank++) {
            for (var group : groups) {
                if (rank >= group.size()) continue;
                KnowledgeHit h = group.get(rank);
                String text = h.content();
                if (!seen.add(text)) continue;
                int length = text.codePointCount(0, text.length());
                if (length > remaining) {
                    selected.add(new KnowledgeHit(h.knowledgeBaseId(), h.knowledgeBaseName(), h.documentId(),
                            h.documentName(), h.chunkId(), h.chunkIndex(), h.location(),
                            text.substring(0, text.offsetByCodePoints(0, remaining)), h.score()));
                    return selected;
                }
                selected.add(h);
                remaining -= length;
                if (remaining == 0 || selected.size() == topK) return selected;
            }
        }
        return selected;
    }

    private static void checkCancelled(CancellationToken token) {
        if (token.isCancelled()) throw new CancellationException("知识检索已取消");
    }
}
