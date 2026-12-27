package com.agentfoundry.knowledge;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.knowledge.KnowledgeRetrievalMapper.Source;
import com.agentfoundry.knowledge.KnowledgeRetrievalMapper.Target;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.ModelSummary;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CancellationException;
import java.util.function.Function;
import java.util.stream.Collectors;

@Service
public class KnowledgeRetrievalService {
    private final KnowledgeRetrievalMapper mapper;
    private final VectorStore vectors;
    private final EmbeddingService embeddings;
    private final LlmModelDirectory models;
    private final AgentKnowledgeAccess agentAccess;

    @Autowired
    public KnowledgeRetrievalService(
            KnowledgeRetrievalMapper mapper,
            VectorStore vectors,
            EmbeddingService embeddings,
            LlmModelDirectory models,
            @Autowired(required = false) AgentKnowledgeAccess agentAccess
    ) {
        this.mapper = mapper;
        this.vectors = vectors;
        this.embeddings = embeddings;
        this.models = models;
        this.agentAccess = agentAccess;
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
        List<Long> candidateIds = baseIds;
        if (agentId != null) {
            if (agentAccess == null) return List.of();
            Set<Long> activeBound = agentAccess.filterActiveBoundBaseIds(agentId, baseIds);
            candidateIds = baseIds.stream().filter(activeBound::contains).distinct().toList();
            if (candidateIds.isEmpty()) return List.of();
        }
        List<Target> rawTargets = mapper.targets(candidateIds);
        if (rawTargets.isEmpty()) return List.of();
        Map<Long, ModelSummary> modelMap = models.findModelsByIds(
                rawTargets.stream().map(Target::modelId).distinct().toList());
        var groups = rawTargets.stream()
                .filter(t -> {
                    ModelSummary m = modelMap.get(t.modelId());
                    return m != null && m.isEmbedding() && m.embeddingDimension() != null;
                })
                .collect(Collectors.groupingBy(Target::modelId, LinkedHashMap::new, Collectors.toList()));
        List<List<KnowledgeHit>> ranked = new ArrayList<>();
        for (var group : groups.entrySet()) {
            checkCancelled(token);
            int dimension = modelMap.get(group.getKey()).embeddingDimension();
            float[] vector = embeddings.embed(group.getKey(), List.of(query), token, 15).getFirst();
            List<KnowledgeHit> hits = new ArrayList<>();
            for (Target target : group.getValue()) {
                checkCancelled(token);
                var scope = new VectorStore.Scope(target.baseId(), target.modelId(), dimension, target.version(), null);
                List<VectorStore.Match> matches = vectors.search(scope, vector, topK, minScore);
                checkCancelled(token);
                if (matches.isEmpty()) continue;
                // 重新检查归属和当前版本。命中后已被移除或替换的片段直接舍弃。
                if (agentId != null && (agentAccess == null
                        || !agentAccess.filterActiveBoundBaseIds(agentId, List.of(target.baseId())).contains(target.baseId()))) {
                    continue;
                }
                var chunkIds = matches.stream().map(VectorStore.Match::chunkId).toList();
                Map<Long, Source> sources = mapper.sources(scope, chunkIds)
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
