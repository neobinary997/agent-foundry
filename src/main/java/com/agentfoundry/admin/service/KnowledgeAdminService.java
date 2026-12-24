package com.agentfoundry.admin.service;

import com.agentfoundry.admin.dto.KnowledgeBaseView;
import com.agentfoundry.admin.dto.PageResult;
import com.agentfoundry.admin.dto.SaveKnowledgeBaseRequest;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.gateway.CancellationToken;
import com.agentfoundry.knowledge.retrieval.KnowledgeHit;
import com.agentfoundry.knowledge.retrieval.KnowledgeRetrievalService;
import com.agentfoundry.knowledge.storage.FileStorage;
import com.agentfoundry.knowledge.store.VectorStore;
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
        if (req.chunkOverlap() >= req.chunkSize()) {
            throw new BizException(ErrorCode.BAD_REQUEST, "重叠长度必须小于分片长度");
        }
        if (id == null) {
            requireModel(req.embeddingModelId());
            return get(mapper.insert(req.name().strip(), req.description(), req.embeddingModelId(),
                    req.chunkSize(), req.chunkOverlap(), !Boolean.FALSE.equals(req.enabled())));
        }
        var base = requireBase(id, true);
        if (base.embeddingModelId() != req.embeddingModelId() || base.chunkSize() != req.chunkSize()
                || base.chunkOverlap() != req.chunkOverlap()) {
            rebuild(base, req.embeddingModelId(), req.chunkSize(), req.chunkOverlap());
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
        rebuild(base, base.embeddingModelId(), base.chunkSize(), base.chunkOverlap());
        return get(id);
    }

    private void rebuild(KnowledgeBase base, long modelId, int size, int overlap) {
        if (jobs.hasWork(base.id())) throw new BizException(ErrorCode.CONFLICT, "请等待当前文档任务完成后再重建");
        requireModel(modelId);
        mapper.startRebuild(base.id(), modelId);
        jobs.enqueue(base.id(), null, modelId, size, overlap);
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
        requireBase(id, false);
        String key = storage.save(file);
        try {
            return transactions.execute(tx -> {
                KnowledgeBase base = writable(id);
                String name = file.getOriginalFilename();
                String format = name.substring(name.lastIndexOf('.') + 1).toLowerCase(Locale.ROOT);
                long docId = mapper.insertDocument(id, name, format, file.getSize(), key, UUID.randomUUID().toString());
                return enqueue(base, docId);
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
        return enqueue(base, docId);
    }

    private KnowledgeDocument enqueue(KnowledgeBase base, long docId) {
        requireModel(base.embeddingModelId());
        long jobId = jobs.enqueue(base.id(), docId, base.embeddingModelId(), base.chunkSize(), base.chunkOverlap());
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

    private void requireModel(long id) {
        var model = models.findByIdForUpdate(id);
        if (model == null || !"EMBEDDING".equals(model.getModelType()) || !Boolean.TRUE.equals(model.getEnabled())
                || !Boolean.TRUE.equals(model.getProviderEnabled())) {
            throw new BizException(ErrorCode.BAD_REQUEST, "请选择已启用且厂商可用的向量模型");
        }
    }
}
