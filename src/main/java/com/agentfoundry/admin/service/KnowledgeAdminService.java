package com.agentfoundry.admin.service;

import com.agentfoundry.admin.dto.KnowledgeBaseView;
import com.agentfoundry.admin.dto.PageResult;
import com.agentfoundry.admin.dto.SaveKnowledgeBaseRequest;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.knowledge.document.ChunkingConfig;
import com.agentfoundry.knowledge.retrieval.KnowledgeHit;
import com.agentfoundry.knowledge.retrieval.KnowledgeRetrievalService;
import com.agentfoundry.knowledge.storage.FileStorage;
import com.agentfoundry.knowledge.store.VectorStore;
import com.agentfoundry.persistence.entity.ChunkingSnapshot;
import com.agentfoundry.persistence.entity.KnowledgeBase;
import com.agentfoundry.persistence.entity.KnowledgeChunk;
import com.agentfoundry.persistence.entity.KnowledgeDocument;
import com.agentfoundry.persistence.mapper.KnowledgeIndexMapper;
import com.agentfoundry.persistence.mapper.KnowledgeMapper;
import com.agentfoundry.persistence.mapper.KnowledgeMapper.Binding;
import com.agentfoundry.persistence.mapper.LlmModelMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.multipart.MultipartFile;

import java.util.List;
import java.util.Locale;
import java.util.UUID;
import java.util.function.BiConsumer;
import java.util.stream.Collectors;

@Service
public class KnowledgeAdminService {
    private final KnowledgeMapper mapper;
    private final KnowledgeIndexMapper jobs;
    private final LlmModelMapper models;
    private final FileStorage storage;
    private final VectorStore vectors;
    private final KnowledgeRetrievalService retrieval;
    private final TransactionTemplate transactions;

    public KnowledgeAdminService(KnowledgeMapper mapper, KnowledgeIndexMapper jobs, LlmModelMapper models,
                                 FileStorage storage, VectorStore vectors, KnowledgeRetrievalService retrieval,
                                 TransactionTemplate transactions) {
        this.mapper = mapper;
        this.jobs = jobs;
        this.models = models;
        this.storage = storage;
        this.vectors = vectors;
        this.retrieval = retrieval;
        this.transactions = transactions;
    }

    public List<KnowledgeBaseView> list(String keyword, Boolean enabled) {
        var bindings = mapper.bindings(null).stream().collect(Collectors.groupingBy(
                Binding::baseId, Collectors.mapping(Binding::agentName, Collectors.toList())));
        return mapper.list(keyword == null ? null : keyword.strip(), enabled).stream()
                .map(b -> KnowledgeBaseView.from(b, bindings.getOrDefault(b.id(), List.of()))).toList();
    }

    public KnowledgeBaseView get(long id) {
        return KnowledgeBaseView.from(requireBase(id, false), mapper.bindings(id).stream().map(Binding::agentName).toList());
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
        if (!mapper.bindings(id).isEmpty()) throw new BizException(ErrorCode.CONFLICT, "请先解除所有 Agent 绑定");
        removeDocuments(id, null);
        mapper.deleteBase(id);
    }

    public List<KnowledgeDocument> documents(long id) {
        requireBase(id, false);
        return mapper.documents(id, null);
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
        return mapper.documents(id, docId).stream().findFirst()
                .orElseThrow(() -> new BizException(ErrorCode.NOT_FOUND, "文档不存在"));
    }

    private int requireModelLimit(long id) {
        var model = models.findByIdForUpdate(id);
        if (model == null || !"EMBEDDING".equals(model.getModelType()) || !Boolean.TRUE.equals(model.getEnabled())
                || !Boolean.TRUE.equals(model.getProviderEnabled()) || model.getMaxInputTokens() == null) {
            throw new BizException(ErrorCode.BAD_REQUEST, "请选择已启用且厂商可用的向量模型");
        }
        return model.getMaxInputTokens();
    }
}
