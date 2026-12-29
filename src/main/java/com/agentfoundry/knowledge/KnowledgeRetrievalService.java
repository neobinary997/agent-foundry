package com.agentfoundry.knowledge;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.knowledge.KnowledgeRetrievalMapper.Reference;
import com.agentfoundry.knowledge.KnowledgeRetrievalMapper.Source;
import com.agentfoundry.knowledge.KnowledgeRetrievalMapper.Target;
import com.agentfoundry.llm.EmbeddingService;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.ModelSummary;
import com.agentfoundry.runtime.api.CancellationToken;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CancellationException;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorCompletionService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.FutureTask;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.function.Function;
import java.util.stream.Collectors;

@Service
public class KnowledgeRetrievalService {
    private static final int MAX_PARALLEL_MODELS = 2;
    private record Result(int index, List<KnowledgeHit> hits) {}
    private final long timeoutNanos;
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
        this(mapper, vectors, embeddings, models, agentAccess, TimeUnit.SECONDS.toNanos(15));
    }

    KnowledgeRetrievalService(KnowledgeRetrievalMapper mapper, VectorStore vectors, EmbeddingService embeddings,
                              LlmModelDirectory models, AgentKnowledgeAccess agentAccess, long timeoutNanos) {
        this.timeoutNanos = timeoutNanos;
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
        if (baseIds == null || baseIds.isEmpty() || query.isBlank() || topK <= 0 || maxChars <= 0) return List.of();
        checkCancelled(token);
        long deadline = System.nanoTime() + timeoutNanos;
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
        var scopes = groups.values().stream().map(group -> group.stream().map(target ->
                new VectorStore.Scope(target.baseId(), target.modelId(),
                        modelMap.get(target.modelId()).embeddingDimension(), target.version(), null)).toList()).toList();
        if (scopes.isEmpty()) return List.of();
        var ranked = searchModels(agentId, scopes, query, topK, minScore, token, deadline);
        checkCancelled(token);
        return merge(ranked, topK, maxChars);
    }

    private List<List<KnowledgeHit>> searchModels(Long agentId, List<List<VectorStore.Scope>> groups,
                                                   String query, int topK, double minScore,
                                                   CancellationToken parent, long deadline) {
        var pool = Executors.newVirtualThreadPerTaskExecutor();
        var queue = new LinkedBlockingQueue<Future<Result>>();
        var completed = new ExecutorCompletionService<Result>(pool, queue);
        var pending = new HashSet<Future<Result>>();
        var cancelled = new FutureTask<Result>(() -> null);
        var results = new ArrayList<>(Collections.nCopies(groups.size(), List.<KnowledgeHit>of()));
        var token = new CancellationToken();
        Runnable cancel = () -> {
            queue.offer(cancelled);
            token.cancel();
        };
        parent.onCancel(cancel);
        int next = 0;
        try {
            for (int done = 0; done < groups.size(); done++) {
                while (next < groups.size() && next - done < MAX_PARALLEL_MODELS) {
                    checkCancelled(token);
                    int index = next++;
                    remaining(deadline);
                    pending.add(completed.submit(() -> new Result(index, searchGroup(agentId, groups.get(index),
                            query, topK, minScore, token, deadline))));
                }
                var future = completed.poll(remaining(deadline), TimeUnit.NANOSECONDS);
                checkCancelled(parent);
                if (future == null) throw timeout();
                remaining(deadline);
                pending.remove(future);
                var result = future.get();
                results.set(result.index(), result.hits());
            }
            return results;
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new CancellationException("知识检索已中断");
        } catch (ExecutionException ex) {
            checkCancelled(parent);
            if (ex.getCause() instanceof RuntimeException failure) throw failure;
            throw new BizException(ErrorCode.UPSTREAM_ERROR, "知识检索失败");
        } finally {
            parent.removeOnCancel(cancel);
            token.cancel();
            pending.forEach(future -> future.cancel(true));
            pool.shutdownNow();
        }
    }

    private List<KnowledgeHit> searchGroup(Long agentId, List<VectorStore.Scope> scopes, String query,
                                           int topK, double minScore, CancellationToken token, long deadline) {
        checkCancelled(token);
        long model = scopes.getFirst().modelId();
        int seconds = (int) Math.ceil(remaining(deadline) / 1_000_000_000.0);
        var vector = embeddings.embed(model, List.of(query), token, seconds).getFirst();
        checkCancelled(token);
        remaining(deadline);
        var candidates = vectors.searchGroup(scopes, vector, topK, minScore);
        checkCancelled(token);
        remaining(deadline);
        Map<Long, Long> versions = scopes.stream().collect(Collectors.toMap(
                VectorStore.Scope::baseId, VectorStore.Scope::activeVersion));
        var hits = new ArrayList<KnowledgeHit>();
        var seen = new HashSet<String>();
        for (int start = 0; start < candidates.size() && seen.size() < topK; start += topK) {
            checkCancelled(token);
            remaining(deadline);
            var batch = candidates.subList(start, Math.min(start + topK, candidates.size()));
            var ids = batch.stream().map(VectorStore.Candidate::baseId).distinct().toList();
            var allowed = agentId == null ? Set.copyOf(ids) : agentAccess.filterActiveBoundBaseIds(agentId, ids);
            var refs = batch.stream().filter(c -> allowed.contains(c.baseId()))
                    .map(c -> new Reference(c.baseId(), versions.get(c.baseId()), c.chunkId())).toList();
            if (refs.isEmpty()) continue;
            checkCancelled(token);
            remaining(deadline);
            Map<Long, Source> sources = mapper.sources(model, refs).stream()
                    .collect(Collectors.toMap(Source::chunkId, Function.identity()));
            checkCancelled(token);
            remaining(deadline);
            for (var candidate : batch) {
                var source = sources.get(candidate.chunkId());
                if (source == null || !allowed.contains(candidate.baseId())) continue;
                hits.add(new KnowledgeHit(candidate.baseId(), source.baseName(), source.documentId(),
                        source.documentName(), source.chunkId(), source.chunkIndex(), source.location(),
                        source.content(), candidate.score()));
                seen.add(source.content());
            }
        }
        checkCancelled(token);
        remaining(deadline);
        return hits;
    }

    private static long remaining(long deadline) {
        long nanos = deadline - System.nanoTime();
        if (nanos <= 0) throw timeout();
        return nanos;
    }

    private static BizException timeout() {
        return new BizException(ErrorCode.UPSTREAM_ERROR, "知识检索超时");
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
