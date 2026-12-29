package com.agentfoundry.knowledge;

import com.agentfoundry.knowledge.document.ChunkingConfig;
import com.agentfoundry.knowledge.document.Document;
import com.agentfoundry.knowledge.document.DocumentChunker;
import com.agentfoundry.knowledge.document.DocumentSource;
import com.agentfoundry.knowledge.document.UploadDocumentSource;
import com.agentfoundry.knowledge.storage.DocumentUpload;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.llm.LlmModelDirectory;
import org.springframework.stereotype.Service;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.web.multipart.MultipartFile;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.ObjectMapper;

import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.UUID;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;
import java.util.function.BiConsumer;

@Service
public class ChunkPreviewService {
    private record Settings(String chunkStrategy, Map<String, Object> chunkConfig, int chunkSize,
                            int chunkOverlap, long embeddingModelId) {}
    private record Scope(long userId, long baseId, java.time.LocalDateTime updatedAt, long modelId,
                         int limit, ChunkingConfig config, KnowledgeIndexMapper.Source source) {}
    private record Cached(Scope scope, long created, ChunkPreview snapshot) {}
    private static final int CACHE_SIZE = 2;
    private static final long TTL = TimeUnit.MINUTES.toNanos(2);
    private final Map<String, Cached> cache = new LinkedHashMap<>();

    private final KnowledgeMapper bases;
    private final LlmModelDirectory models;
    private final UploadDocumentSource uploads;
    private final DocumentChunker chunker;
    private final ObjectMapper json;
    private final Semaphore slots = new Semaphore(2);

    public ChunkPreviewService(KnowledgeMapper bases, LlmModelDirectory models, UploadDocumentSource uploads,
                               DocumentChunker chunker, ObjectMapper json) {
        this.bases = bases;
        this.models = models;
        this.uploads = uploads;
        this.chunker = chunker;
        this.json = json;
    }

    public ChunkPreview preview(long baseId, Long documentId, MultipartFile file, String config, int page, int pageSize) {
        return preview(null, baseId, documentId, file, null, config, page, pageSize);
    }

    public ChunkPreview preview(Long userId, long baseId, Long documentId, MultipartFile file, String previewId,
                                String config, int page, int pageSize) {
        if (previewId == null ? (documentId == null) == (file == null)
                : (file != null || userId == null || previewId.length() != 36)) {
            throw new BizException(ErrorCode.BAD_REQUEST, "请选择一个上传文件或库内文档");
        }
        if (page < 1 || pageSize < 1 || pageSize > 100) {
            throw new BizException(ErrorCode.BAD_REQUEST, "页码须为正数，每页最多 100 个分片");
        }
        KnowledgeBase base = bases.base(baseId, false);
        if (base == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "知识库不存在");
        }
        Settings settings = readSettings(config);
        var policy = new ChunkingConfig(settings.chunkStrategy(), settings.chunkSize(), settings.chunkOverlap(),
                settings.chunkConfig());
        var model = models.findModel(settings.embeddingModelId()).orElse(null);
        if (model == null || model.maxInputTokens() == null) {
            throw new BizException(ErrorCode.BAD_REQUEST, "请选择有效的向量模型");
        }
        int limit = model.maxInputTokens();
        int effectiveSize = policy.effectiveSize(limit);
        var source = documentId == null ? null : bases.previewSource(baseId, documentId);
        if (documentId != null && source == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "知识库中不存在该文档");
        }
        var scope = userId == null ? null : new Scope(userId, baseId, base.updatedAt(),
                settings.embeddingModelId(), limit, policy, source);
        if (previewId != null) {
            synchronized (cache) {
                expire();
                Cached cached = cache.get(previewId);
                if (cached == null || !cached.scope().equals(scope)) {
                    throw new BizException(ErrorCode.CONFLICT, "预览已过期或配置已变化，请重新预览");
                }
                return cached.snapshot().page(page, pageSize);
            }
        }
        if (!slots.tryAcquire()) {
            throw new BizException(ErrorCode.CONFLICT, "正在处理其他预览，请稍后重试");
        }
        try {
            Document document;
            String token = null;
            if (file != null) {
                byte[] bytes = DocumentUpload.read(file);
                String name = file.getOriginalFilename();
                document = uploads.parse(new DocumentSource.Input(null, null, null, null, name), bytes);
                token = fingerprint(baseId, settings.embeddingModelId(), policy, limit, name, digest(bytes));
            } else {
                document = uploads.load(new DocumentSource.Input(source.sourceId(), source.sourceVersion(),
                        source.sourceUpdatedAt(), source.storageKey(), source.fileName()));
            }
            String id = scope == null ? null : UUID.randomUUID().toString();
            var snapshot = ChunkPreview.snapshot(chunker.split(document, policy, limit), effectiveSize, token, id);
            if (scope != null) {
                synchronized (cache) {
                    expire();
                    if (cache.size() >= CACHE_SIZE) cache.remove(cache.keySet().iterator().next());
                    cache.put(id, new Cached(scope, System.nanoTime(), snapshot));
                }
            }
            return snapshot.page(page, pageSize);
        } finally {
            slots.release();
        }
    }

    @Scheduled(fixedDelay = 30000)
    void expire() {
        long now = System.nanoTime();
        synchronized (cache) {
            cache.values().removeIf(entry -> now - entry.created() >= TTL);
        }
    }

    private Settings readSettings(String config) {
        if (config == null || config.length() > 4096) throw invalidSettings();
        try {
            Settings value = json.readerFor(Settings.class)
                    .with(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES, DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
                    .without(DeserializationFeature.ACCEPT_FLOAT_AS_INT)
                    .readValue(config);
            if (value == null || value.chunkSize() < 100 || value.chunkSize() > 5000
                    || value.chunkStrategy() == null || value.embeddingModelId() < 1) throw invalidSettings();
            return value;
        } catch (JacksonException ex) {
            throw invalidSettings();
        }
    }

    private static BizException invalidSettings() {
        return new BizException(ErrorCode.BAD_REQUEST, "预览配置无效，请检查切分策略、模型和分片参数");
    }

    // Hash file bytes before the transaction. The caller then checks the active settings under row locks.
    public BiConsumer<KnowledgeBase, Integer> verifyUpload(MultipartFile file, String token) {
        String fileHash = digest(DocumentUpload.read(file));
        String name = file.getOriginalFilename();
        return (base, limit) -> {
            String expected = fingerprint(base.id(), base.embeddingModelId(), base.chunkingConfig(), limit, name, fileHash);
            if (!expected.equals(token)) {
                throw new BizException(ErrorCode.CONFLICT, "文件或知识库配置已变化，请重新预览后再上传");
            }
        };
    }

    private String fingerprint(long baseId, long modelId, ChunkingConfig config, int maxInputTokens,
                               String filename, String fileHash) {
        return digest(json.writeValueAsBytes(List.of(baseId, modelId, config.strategy(), config.chunkSize(),
                config.chunkOverlap(), new TreeMap<>(config.options()), maxInputTokens, filename, fileHash)));
    }

    private static String digest(byte[] bytes) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }
}
