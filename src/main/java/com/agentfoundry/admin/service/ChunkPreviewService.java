package com.agentfoundry.admin.service;

import com.agentfoundry.admin.dto.ChunkPreview;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.knowledge.document.ChunkingConfig;
import com.agentfoundry.knowledge.document.Document;
import com.agentfoundry.knowledge.document.DocumentChunker;
import com.agentfoundry.knowledge.document.DocumentSource;
import com.agentfoundry.knowledge.document.UploadDocumentSource;
import com.agentfoundry.knowledge.storage.DocumentUpload;
import com.agentfoundry.persistence.entity.KnowledgeBase;
import com.agentfoundry.persistence.mapper.KnowledgeMapper;
import com.agentfoundry.persistence.mapper.LlmModelMapper;
import org.springframework.stereotype.Service;
import org.springframework.web.multipart.MultipartFile;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.ObjectMapper;

import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.Semaphore;
import java.util.function.BiConsumer;

@Service
public class ChunkPreviewService {
    private record Settings(String chunkStrategy, Map<String, Object> chunkConfig, int chunkSize,
                            int chunkOverlap, long embeddingModelId) {}

    private final KnowledgeMapper bases;
    private final LlmModelMapper models;
    private final UploadDocumentSource uploads;
    private final DocumentChunker chunker;
    private final ObjectMapper json;
    private final Semaphore slots = new Semaphore(2);

    public ChunkPreviewService(KnowledgeMapper bases, LlmModelMapper models, UploadDocumentSource uploads,
                               DocumentChunker chunker, ObjectMapper json) {
        this.bases = bases;
        this.models = models;
        this.uploads = uploads;
        this.chunker = chunker;
        this.json = json;
    }

    public ChunkPreview preview(long baseId, Long documentId, MultipartFile file, String config, int page, int pageSize) {
        if ((documentId == null) == (file == null)) {
            throw new BizException(ErrorCode.BAD_REQUEST, "请选择一个上传文件或库内文档");
        }
        if (page < 1 || pageSize < 1 || pageSize > 100) {
            throw new BizException(ErrorCode.BAD_REQUEST, "页码须为正数，每页最多 100 个分片");
        }
        if (bases.base(baseId, false) == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "知识库不存在");
        }
        Settings settings = readSettings(config);
        var policy = new ChunkingConfig(settings.chunkStrategy(), settings.chunkSize(), settings.chunkOverlap(),
                settings.chunkConfig());
        var model = models.findById(settings.embeddingModelId());
        if (model == null || model.getMaxInputTokens() == null) {
            throw new BizException(ErrorCode.BAD_REQUEST, "请选择有效的向量模型");
        }
        int limit = model.getMaxInputTokens();
        int effectiveSize = policy.effectiveSize(limit);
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
                var item = bases.previewSource(baseId, documentId);
                if (item == null) throw new BizException(ErrorCode.NOT_FOUND, "知识库中不存在该文档");
                document = uploads.load(new DocumentSource.Input(item.sourceId(), item.sourceVersion(),
                        item.sourceUpdatedAt(), item.storageKey(), item.fileName()));
            }
            return ChunkPreview.from(chunker.split(document, policy, limit), page, pageSize, effectiveSize, token);
        } finally {
            slots.release();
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
