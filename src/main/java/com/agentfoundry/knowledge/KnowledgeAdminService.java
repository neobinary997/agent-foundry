package com.agentfoundry.knowledge;

import com.agentfoundry.common.api.PageResult;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.knowledge.document.ChunkingConfig;
import com.agentfoundry.knowledge.storage.FileStorage;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.ModelSummary;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.multipart.MultipartFile;

import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.function.BiConsumer;

@Service
public class KnowledgeAdminService {
    private final KnowledgeMapper mapper;
    private final KnowledgeIndexMapper jobs;
    private final LlmModelDirectory models;
    private final FileStorage storage;
    private final VectorStore vectors;
    private final KnowledgeRetrievalService retrieval;
    private final TransactionTemplate transactions;
    private final KnowledgeBaseBindingLookup bindingLookup;

    @Autowired
    public KnowledgeAdminService(KnowledgeMapper mapper, KnowledgeIndexMapper jobs, LlmModelDirectory models,
                                 FileStorage storage, VectorStore vectors, KnowledgeRetrievalService retrieval,
                                 TransactionTemplate transactions,
                                 @Autowired(required = false) KnowledgeBaseBindingLookup bindingLookup) {
        this.mapper = mapper;
        this.jobs = jobs;
        this.models = models;
        this.storage = storage;
        this.vectors = vectors;
        this.retrieval = retrieval;
        this.transactions = transactions;
        this.bindingLookup = bindingLookup;
    }

    public List<KnowledgeBaseView> list(String keyword, Boolean enabled) {
        List<KnowledgeBase> bases = mapper.list(keyword == null ? null : keyword.strip(), enabled);
        if (bases.isEmpty()) {
            return List.of();
        }
        List<Long> baseIds = bases.stream().map(KnowledgeBase::id).toList();
        List<Long> modelIds = bases.stream().map(KnowledgeBase::embeddingModelId).distinct().toList();
        Map<Long, ModelSummary> modelMap = models.findModelsByIds(modelIds);
        Map<Long, List<String>> bindings = bindingLookup == null ? Map.of() : bindingLookup.findBoundAgentNames(baseIds);
        return bases.stream()
                .map(b -> KnowledgeBaseView.from(b, modelMap.get(b.embeddingModelId()), bindings.getOrDefault(b.id(), List.of())))
                .toList();
    }

    public KnowledgeBaseView get(long id) {
        KnowledgeBase base = requireBase(id, false);
        ModelSummary model = models.findModel(base.embeddingModelId()).orElse(null);
        List<String> agentNames = bindingLookup == null
                ? List.of()
                : bindingLookup.findBoundAgentNames(List.of(id)).getOrDefault(id, List.of());
        return KnowledgeBaseView.from(base, model, agentNames);
    }

    @Transactional
    public KnowledgeBaseView save(Long id, SaveKnowledgeBaseRequest req) {
        if (id == null) {
            var config = new ChunkingConfig(req.chunkStrategy(), req.chunkSize(), req.chunkOverlap(), req.chunkConfig());
            config.effectiveSize(requireModelLimit(req.embeddingModelId()));
            return get(mapper.insert(req.name().strip(), req.description(), req.embeddingModelId(),
                    ChunkingSnapshot.from(config), !Boolean.FALSE.equals(req.enabled())));
        }
        var base = requireBase(id, true);
        // Read the count after taking the base lock: uploads need not change the base timestamp.
        if ((req.expectedUpdatedAt() != null && !req.expectedUpdatedAt().equals(base.updatedAt()))
                || (req.expectedDocumentCount() != null && req.expectedDocumentCount() != mapper.countDocuments(id))) {
            throw new BizException(ErrorCode.CONFLICT, "知识库配置或文档数量已变化，请刷新后重新确认");
        }
        var current = base.chunkingConfig();
        // 兼容只传长度、重叠量的旧客户端，避免编辑名称时切换策略或重置专属参数。
        String strategy = req.chunkStrategy() == null ? current.strategy() : req.chunkStrategy();
        var options = req.chunkStrategy() == null && req.chunkConfig() == null ? current.options() : req.chunkConfig();
        var config = new ChunkingConfig(strategy, req.chunkSize(), req.chunkOverlap(), options);
        if (base.embeddingModelId() != req.embeddingModelId() || !config.equals(current)) {
            rebuild(base, req.embeddingModelId(), config);
        }
        mapper.update(id, req.name().strip(), req.description(), req.enabled() == null ? base.enabled() : req.enabled());
        return get(id);
    }

    @Transactional
    public KnowledgeBaseView toggle(long id, boolean enabled) {
        requireBase(id, true);
        mapper.toggle(id, enabled);
        return get(id);
    }

    @Transactional
    public KnowledgeBaseView rebuild(long id) {
        var base = requireBase(id, true);
        rebuild(base, base.embeddingModelId(), base.chunkingConfig());
        return get(id);
    }

    private void rebuild(KnowledgeBase base, long modelId, ChunkingConfig config) {
        if (jobs.hasWork(base.id())) throw new BizException(ErrorCode.CONFLICT, "请等待当前文档任务完成后再重建");
        int limit = requireModelLimit(modelId);
        config.effectiveSize(limit);
        var snapshot = ChunkingSnapshot.from(config);
        // 锁等待期间文档数量可能变化，在更新语句中重新确认空库条件。
        if (mapper.configureEmpty(base.id(), modelId, snapshot) > 0) return;
        mapper.startRebuild(base.id(), modelId);
        jobs.enqueue(base.id(), null, modelId, snapshot, limit);
    }

    @Transactional
    public void delete(long id) {
        requireBase(id, true);
        if (bindingLookup != null && bindingLookup.hasBoundAgents(id)) {
            throw new BizException(ErrorCode.CONFLICT, "请先解除所有 Agent 绑定");
        }
        removeDocuments(id, null);
        mapper.deleteBase(id);
    }

    public PageResult<KnowledgeDocument> documents(long id, int page, int pageSize) {
        var base = requireBase(id, false);
        int size = Math.clamp(pageSize, 1, 100);
        int current = Math.max(1, page);
        var rows = mapper.documents(id, null, (long) (current - 1) * size, size);
        return new PageResult<>(rows, base.documentCount(), current, size);
    }

    public KnowledgeProgress progress(long id, List<Long> ids) {
        if (ids.size() > 100 || ids.stream().anyMatch(value -> value == null || value <= 0)) {
            throw new BizException(ErrorCode.BAD_REQUEST, "任务标识无效或数量超过 100");
        }
        var state = mapper.state(id);
        if (state == null) throw new BizException(ErrorCode.NOT_FOUND, "知识库不存在");
        return new KnowledgeProgress(state, mapper.progress(id, ids));
    }

    public KnowledgeDocument upload(long id, MultipartFile file) {
        return upload(id, file, (base, limit) -> {});
    }

    public KnowledgeDocument upload(long id, MultipartFile file, BiConsumer<KnowledgeBase, Integer> validatePreview) {
        requireBase(id, false);
        String key = storage.save(file);
        try {
            return transactions.execute(tx -> {
                KnowledgeBase base = writable(id);
                int limit = requireModelLimit(base.embeddingModelId());
                validatePreview.accept(base, limit);
                String name = file.getOriginalFilename();
                String format = name.substring(name.lastIndexOf('.') + 1).toLowerCase(Locale.ROOT);
                long docId = mapper.insertDocument(id, name, format, file.getSize(), key, UUID.randomUUID().toString());
                return enqueue(base, docId, limit);
            });
        } catch (RuntimeException failure) {
            try {
                storage.delete(key);
            } catch (RuntimeException cleanup) {
                failure.addSuppressed(cleanup);
            }
            throw failure;
        }
    }

    @Transactional
    public KnowledgeDocument retry(long id, long docId) {
        KnowledgeBase base = writable(id);
        KnowledgeDocument doc = requireDocument(id, docId);
        if ("PENDING".equals(doc.status()) || "PROCESSING".equals(doc.status())) {
            throw new BizException(ErrorCode.CONFLICT, "文档正在处理中");
        }
        return enqueue(base, docId, requireModelLimit(base.embeddingModelId()));
    }

    private KnowledgeDocument enqueue(KnowledgeBase base, long docId, int limit) {
        var config = base.chunkingConfig();
        config.effectiveSize(limit);
        long jobId = jobs.enqueue(base.id(), docId, base.embeddingModelId(), ChunkingSnapshot.from(config), limit);
        jobs.linkJob(base.id(), docId, jobId);
        return requireDocument(base.id(), docId);
    }

    @Transactional
    public void deleteDocument(long id, long docId) {
        writable(id);
        requireDocument(id, docId);
        removeDocuments(id, docId);
    }

    private void removeDocuments(long id, Long docId) {
        jobs.deleteJobs(id, docId);
        vectors.delete(id, docId, null, false);
        jobs.deleteChunks(id, docId, null, false);
        mapper.enqueueFileDeletion(id, docId);
        mapper.deleteDocuments(id, docId);
    }

    public PageResult<KnowledgeChunk> chunks(long id, long docId, int page, int pageSize) {
        KnowledgeDocument doc = requireDocument(id, docId);
        int current = Math.max(1, page);
        int size = Math.clamp(pageSize, 1, 100);
        return new PageResult<>(mapper.chunks(id, docId, (long) (current - 1) * size, size),
                doc.chunkCount(), current, size);
    }

    public List<KnowledgeHit> search(long id, String query, int topK, double minScore) {
        if (!requireBase(id, false).enabled()) throw new BizException(ErrorCode.CONFLICT, "知识库已停用");
        return retrieval.search(List.of(id), query.strip(), topK, minScore, 100_000, CancellationToken.none());
    }

    private KnowledgeBase writable(long id) {
        KnowledgeBase base = requireBase(id, true);
        if (base.pendingModelId() != null) throw new BizException(ErrorCode.CONFLICT, "请等待整库重建完成");
        return base;
    }

    private KnowledgeBase requireBase(long id, boolean lock) {
        KnowledgeBase base = mapper.base(id, lock);
        if (base == null) throw new BizException(ErrorCode.NOT_FOUND, "知识库不存在");
        return base;
    }

    private KnowledgeDocument requireDocument(long id, long docId) {
        return mapper.documents(id, docId, 0, 1).stream().findFirst()
                .orElseThrow(() -> new BizException(ErrorCode.NOT_FOUND, "文档不存在"));
    }

    private int requireModelLimit(long id) {
        return models.requireEnabledEmbeddingModelForUpdate(id).maxInputTokens();
    }
}
