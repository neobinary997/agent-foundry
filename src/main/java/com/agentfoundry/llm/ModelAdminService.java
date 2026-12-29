package com.agentfoundry.llm;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Locale;
import java.util.Objects;

@Service
public class ModelAdminService {

    private static final int DEFAULT_CONTEXT_WINDOW = 128000;

    private final LlmModelMapper modelMapper;
    private final LlmProviderMapper providerMapper;
    private final List<ModelUsageGuard> usageGuards;

    public ModelAdminService(
            LlmModelMapper modelMapper,
            LlmProviderMapper providerMapper
    ) {
        this(modelMapper, providerMapper, List.of());
    }

    @Autowired
    public ModelAdminService(
            LlmModelMapper modelMapper,
            LlmProviderMapper providerMapper,
            List<ModelUsageGuard> usageGuards
    ) {
        this.modelMapper = modelMapper;
        this.providerMapper = providerMapper;
        this.usageGuards = usageGuards == null ? List.of() : List.copyOf(usageGuards);
    }

    public record Summary(long id, boolean enabled, boolean providerEnabled, String modelType) {}

    public List<Summary> summaries(Long providerId, String keyword, Boolean enabled, String modelType) {
        String normalizedKeyword = keyword != null && !keyword.isBlank() ? keyword.trim() : null;
        String type = modelType == null || modelType.isBlank() ? null : parseType(modelType);
        return modelMapper.findSummaries(providerId, normalizedKeyword, enabled, type);
    }

    public List<ModelView> list(Long providerId, String keyword, Boolean enabled, String modelType) {
        String normalizedKeyword = keyword != null && !keyword.isBlank() ? keyword.trim() : null;
        String type = modelType == null || modelType.isBlank() ? null : parseType(modelType);
        return modelMapper.findAll(providerId, normalizedKeyword, enabled, type).stream()
                .map(ModelView::from)
                .toList();
    }

    public ModelView getById(Long id) {
        return ModelView.from(requireModel(id, false));
    }

    @Transactional
    public ModelView create(SaveModelRequest req) {
        return save(null, req);
    }

    @Transactional
    public ModelView update(Long id, SaveModelRequest req) {
        return save(id, req);
    }

    private ModelView save(Long id, SaveModelRequest req) {
        LlmProviderEntity provider = providerMapper.findByIdForUpdate(req.providerId());
        if (provider == null) {
            throw new BizException(ErrorCode.BAD_REQUEST, "所属模型厂商不存在: providerId=" + req.providerId());
        }
        LlmModelEntity model = id == null ? new LlmModelEntity() : requireModel(id, true);
        String type = req.modelType() == null ? model.getModelType() : parseType(req.modelType());
        String code = req.modelCode().trim();
        LlmModelEntity duplicate = modelMapper.findByProviderAndCode(req.providerId(), code);
        if (duplicate != null && (id == null || !id.equals(duplicate.getId()))) {
            throw new BizException(ErrorCode.CONFLICT, "同一厂商下已存在相同模型标识: " + code);
        }
        boolean changedType = !type.equals(model.getModelType());
        if (id != null && changedType) {
            for (ModelUsageGuard guard : usageGuards) {
                guard.ensureCanChangeType(id);
            }
        }
        if (id != null && "EMBEDDING".equals(model.getModelType())
                && (changedType || !req.providerId().equals(model.getProviderId()) || !code.equals(model.getModelCode())
                    || !Objects.equals(req.embeddingDimension(), model.getEmbeddingDimension()))) {
            for (ModelUsageGuard guard : usageGuards) {
                guard.ensureCanMutateEmbedding(id, false);
            }
        }

        if ("EMBEDDING".equals(type)) {
            if (!"OPENAI".equals(provider.getProtocol())) {
                throw new BizException(ErrorCode.BAD_REQUEST, "向量模型仅支持 OpenAI 兼容协议");
            }
            if (req.embeddingDimension() == null || req.embeddingDimension() < 1 || req.embeddingDimension() > 16000
                    || req.maxInputTokens() == null || req.maxInputTokens() < 1) {
                throw new BizException(ErrorCode.BAD_REQUEST, "请填写向量维度（1 ~ 16000）和单条最大输入 Token");
            }
            model.setEmbeddingDimension(req.embeddingDimension());
            model.setContextWindow(req.maxInputTokens());
            model.setMaxOutputTokens(null);
            model.setSupportTools(false);
            model.setSupportReasoning(false);
        } else {
            int window = req.contextWindow() != null ? req.contextWindow()
                    : id == null || changedType ? DEFAULT_CONTEXT_WINDOW : model.getContextWindow();
            if (window < 1024) {
                throw new BizException(ErrorCode.BAD_REQUEST, "上下文窗口不能小于 1024");
            }
            model.setEmbeddingDimension(null);
            model.setContextWindow(window);
            model.setMaxOutputTokens(req.maxOutputTokens());
            model.setSupportTools(req.supportTools() != null ? req.supportTools()
                    : id == null || changedType || Boolean.TRUE.equals(model.getSupportTools()));
            model.setSupportReasoning(req.supportReasoning() != null ? req.supportReasoning()
                    : Boolean.TRUE.equals(model.getSupportReasoning()));
        }

        model.setProviderId(req.providerId());
        model.setModelCode(code);
        model.setModelType(type);
        model.setDisplayName(req.displayName().trim());
        model.setEnabled(req.enabled() != null ? req.enabled() : id == null || Boolean.TRUE.equals(model.getEnabled()));
        if (id == null) {
            modelMapper.insert(model);
        } else {
            modelMapper.update(model);
        }
        return getById(model.getId());
    }

    @Transactional
    public ModelView toggleEnabled(Long id, boolean enabled) {
        requireModel(id, true);
        modelMapper.updateEnabled(id, enabled);
        return getById(id);
    }

    @Transactional
    public void delete(Long id) {
        requireModel(id, true);
        for (ModelUsageGuard guard : usageGuards) {
            guard.ensureCanDelete(id);
        }
        modelMapper.deleteById(id);
    }

    static String parseType(String raw) {
        String type = raw == null ? "CHAT" : raw.trim().toUpperCase(Locale.ROOT);
        if (!"CHAT".equals(type) && !"EMBEDDING".equals(type)) {
            throw new BizException(ErrorCode.BAD_REQUEST, "模型类型仅支持 CHAT 或 EMBEDDING");
        }
        return type;
    }

    private LlmModelEntity requireModel(Long id, boolean lock) {
        LlmModelEntity entity = lock ? modelMapper.findByIdForUpdate(id) : modelMapper.findById(id);
        if (entity == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "模型不存在: id=" + id);
        }
        return entity;
    }
}
