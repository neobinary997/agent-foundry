package com.agentfoundry.runtime;

import com.agentfoundry.knowledge.retrieval.KnowledgeHit;

import java.util.ArrayList;
import java.util.List;

public record KnowledgeTrace(String status, long durationMs, List<Source> hits, String mode, List<Call> calls) {
    public KnowledgeTrace {
        // Legacy runs stored just the summary of a single automatic search.
        if (mode == null) mode = "AUTO";
        if (calls == null) calls = List.of(new Call(status, durationMs, hits));
    }

    public record Source(long knowledgeBaseId, long documentId, long chunkId, double score, Integer id) {}

    public record Call(String status, long durationMs, List<Source> hits) {
        static Call of(String status, long durationMs, List<KnowledgeHit> hits, int previousCount) {
            List<Source> sources = new ArrayList<>(hits.size());
            for (var hit : hits) {
                sources.add(new Source(hit.knowledgeBaseId(), hit.documentId(), hit.chunkId(), hit.score(),
                        previousCount + sources.size() + 1));
            }
            return new Call(status, durationMs, List.copyOf(sources));
        }

        String summary() {
            return switch (status) {
                case "HIT" -> "知识库检索命中 " + hits.size() + " 个新分片";
                case "EMPTY" -> "未命中新资料";
                case "LIMIT" -> "达到知识库检索限制";
                default -> "知识库检索失败";
            };
        }
    }

    static KnowledgeTrace automatic(Call call) {
        return new KnowledgeTrace(call.status(), call.durationMs(), call.hits(), "AUTO", List.of(call));
    }

    static KnowledgeTrace tool(List<Call> calls) {
        var hits = calls.stream().flatMap(c -> c.hits().stream()).toList();
        String status = calls.isEmpty() ? "NOT_CALLED" : hits.isEmpty() ? calls.getLast().status() : "HIT";
        return new KnowledgeTrace(status, calls.stream().mapToLong(Call::durationMs).sum(), hits, "TOOL", List.copyOf(calls));
    }
}
