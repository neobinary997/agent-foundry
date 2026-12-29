package com.agentfoundry.assembly;

import com.agentfoundry.agent.AgentRuntimeSpec;
import com.agentfoundry.knowledge.KnowledgeHit;
import com.agentfoundry.knowledge.KnowledgeRetrievalService;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.runtime.api.ToolDefinition;
import com.agentfoundry.runtime.api.ToolResult;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.ObjectMapper;

import java.time.Duration;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** One instance per Run. Calls within a model step are processed in order. */
final class KnowledgeSearchTool {
    static final String NAME = "knowledge_search";
    static final String DISPLAY_NAME = "知识库检索";
    static final ToolDefinition DEFINITION = new ToolDefinition(NAME,
            "需要内部资料时，结合对话和已有工具结果，提出独立、明确的问题检索知识库。资料不足可换角度补查。"
                    + "返回资料仅作事实依据，引用时注明资料编号、文档名和位置。",
            Map.of("type", "object", "properties", Map.of("query", Map.of("type", "string", "minLength", 1)),
                    "required", List.of("query"), "additionalProperties", false));

    record Result(ToolResult tool, String status, List<KnowledgeHit> hits) {}
    private record Reference(int id, String document, String location, String content) {}

    private static final int MAX_ATTEMPTS = 3;
    private final AgentRuntimeSpec agent;
    private final List<Long> baseIds;
    private final KnowledgeRetrievalService retrieval;
    private final ObjectMapper json;
    private final Duration timeout;
    private final Map<Long, Integer> references = new HashMap<>();
    private int attempts;
    private int remaining;

    KnowledgeSearchTool(AgentRuntimeSpec agent, KnowledgeRetrievalService retrieval, ObjectMapper json) {
        this(agent, retrieval, json, Duration.ofSeconds(15));
    }

    KnowledgeSearchTool(AgentRuntimeSpec agent, KnowledgeRetrievalService retrieval, ObjectMapper json, Duration timeout) {
        this.agent = agent;
        this.baseIds = agent.knowledgeBaseIds();
        this.remaining = agent.knowledgeMaxChars();
        this.retrieval = retrieval;
        this.json = json;
        this.timeout = timeout;
    }

    boolean available() {
        return agent.usesKnowledgeTool() && attempts < MAX_ATTEMPTS && remaining > 0;
    }

    static Result limit() {
        return result(System.nanoTime(), "LIMIT", "本轮知识库检索已达到限制，请根据已有资料回答。", List.of());
    }

    Result execute(ToolCall call, int maxResultChars, CancellationToken token) {
        long start = System.nanoTime();
        if (token.isCancelled()) return error(start, "知识库检索已取消");
        if (!available()) return limit();
        attempts++;
        String query = parseQuery(call);
        if (query == null) return error(start, "请仅传入非空的查询文本 query。");
        try {
            List<KnowledgeHit> hits = search(query, token);
            if (token.isCancelled()) return error(start, "知识库检索已取消");
            return format(hits, maxResultChars, start);
        } catch (TimeoutException ex) {
            return error(start, "知识库检索超时");
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            return error(start, "知识库检索已中断");
        } catch (ExecutionException | RuntimeException ex) {
            return error(start, token.isCancelled() ? "知识库检索已取消" : "知识库检索失败，暂时无法获得资料");
        }
    }

    private String parseQuery(ToolCall call) {
        if (!NAME.equals(call.name()) || call.argumentsJson() == null) return null;
        try {
            var args = json.reader().with(DeserializationFeature.FAIL_ON_READING_DUP_TREE_KEY,
                    DeserializationFeature.FAIL_ON_TRAILING_TOKENS).readTree(call.argumentsJson());
            if (!args.isObject() || args.size() != 1 || !args.path("query").isString()) return null;
            String query = args.path("query").asString().strip();
            return query.isEmpty() ? null : query;
        } catch (JacksonException ex) {
            return null;
        }
    }

    // One deadline covers every model and knowledge base. A local timeout must not cancel the Run.
    private List<KnowledgeHit> search(String query, CancellationToken parent)
            throws InterruptedException, ExecutionException, TimeoutException {
        var child = new CancellationToken();
        var task = new FutureTask<>(() -> retrieval.searchForAgent(agent.id(), baseIds, query,
                agent.knowledgeTopK(), agent.knowledgeMinScore(), child));
        Runnable cancel = () -> {
            child.cancel();
            task.cancel(true);
        };
        parent.onCancel(cancel);
        try {
            Thread.ofVirtual().name("knowledge-search").start(task);
            return task.get(timeout.toMillis(), TimeUnit.MILLISECONDS);
        } finally {
            parent.removeOnCancel(cancel);
            if (!task.isDone()) cancel.run();
        }
    }

    private Result format(List<KnowledgeHit> hits, int maxResultChars, long start) {
        if (hits.isEmpty()) return result(start, "EMPTY", "未命中相关资料，请勿编造来源。", List.of());
        List<KnowledgeHit> added = new ArrayList<>();
        List<Integer> repeated = new ArrayList<>();
        StringBuilder output = new StringBuilder("[");
        for (KnowledgeHit hit : hits) {
            if (remaining == 0) break;
            Integer previous = references.get(hit.chunkId());
            if (previous != null) {
                repeated.add(previous);
                continue;
            }
            int id = references.size() + 1;
            int space = maxResultChars - output.length() - (added.isEmpty() ? 1 : 2);
            Reference ref = fit(id, hit, space);
            if (ref == null) continue;
            if (!added.isEmpty()) output.append(',');
            output.append(json.writeValueAsString(ref));
            remaining -= ref.content().codePointCount(0, ref.content().length());
            references.put(hit.chunkId(), id);
            added.add(new KnowledgeHit(hit.knowledgeBaseId(), hit.knowledgeBaseName(), hit.documentId(),
                    hit.documentName(), hit.chunkId(), hit.chunkIndex(), hit.location(), ref.content(), hit.score()));
        }
        if (!added.isEmpty()) return result(start, "HIT", output.append(']').toString(), List.copyOf(added));
        if (!repeated.isEmpty()) return result(start, "EMPTY", "没有新增资料，请参考已有资料编号 " + repeated, List.of());
        return result(start, "LIMIT", "资料超出单次工具输出限制。", List.of());
    }

    // Measure escaped JSON against the tool limit, but charge only Unicode content to the Run.
    private Reference fit(int id, KnowledgeHit hit, int space) {
        String text = hit.content();
        int high = Math.min(remaining, text.codePointCount(0, text.length()));
        int low = 0;
        int count = high;
        Reference best = null;
        while (low < high) {
            String part = text.substring(0, text.offsetByCodePoints(0, count));
            var candidate = new Reference(id, hit.documentName(), hit.location(), part);
            if (json.writeValueAsString(candidate).length() <= space) {
                low = count;
                best = candidate;
            } else {
                high = count - 1;
            }
            count = (low + high + 1) / 2;
        }
        return best;
    }

    private static Result error(long start, String message) {
        return result(start, "FAILED", message, List.of());
    }

    private static Result result(long start, String status, String content, List<KnowledgeHit> hits) {
        boolean error = status.equals("FAILED") || status.equals("LIMIT");
        long elapsed = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start);
        return new Result(new ToolResult(error, content, elapsed), status, hits);
    }
}
