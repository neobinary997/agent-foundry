package com.agentfoundry.llm;

import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.gateway.LlmProtocol;
import org.springframework.stereotype.Component;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

@Component
class DefaultLlmModelDirectory implements LlmModelDirectory {

    private static final int DEFAULT_TIMEOUT_SECONDS = 120;

    private final LlmModelMapper modelMapper;
    private final LlmProviderMapper providerMapper;
    private final CryptoService cryptoService;
    private final ObjectMapper objectMapper;

    DefaultLlmModelDirectory(
            LlmModelMapper modelMapper,
            LlmProviderMapper providerMapper,
            CryptoService cryptoService,
            ObjectMapper objectMapper
    ) {
        this.modelMapper = modelMapper;
        this.providerMapper = providerMapper;
        this.cryptoService = cryptoService;
        this.objectMapper = objectMapper;
    }

    @Override
    public List<Long> findIdsByDisplayName(String lowerKeyword) {
        return modelMapper.findIdsByDisplayName(lowerKeyword);
    }

    @Override
    public Optional<ModelSummary> findModel(long modelId) {
        LlmModelEntity entity = modelMapper.findById(modelId);
        return entity == null ? Optional.empty() : Optional.of(toSummary(entity));
    }

    @Override
    public Optional<ModelSummary> findModelForUpdate(long modelId) {
        LlmModelEntity entity = modelMapper.findByIdForUpdate(modelId);
        return entity == null ? Optional.empty() : Optional.of(toSummary(entity));
    }

    @Override
    public Map<Long, ModelSummary> findModelsByIds(Collection<Long> modelIds) {
        if (modelIds == null || modelIds.isEmpty()) {
            return Map.of();
        }
        List<Long> ids = modelIds.stream().filter(id -> id != null && id > 0).distinct().toList();
        if (ids.isEmpty()) {
            return Map.of();
        }
        Map<Long, ModelSummary> result = new LinkedHashMap<>();
        for (LlmModelEntity entity : modelMapper.findByIds(ids)) {
            result.put(entity.getId(), toSummary(entity));
        }
        return result;
    }

    @Override
    public ModelSummary requireEnabledEmbeddingModelForUpdate(long modelId) {
        LlmModelEntity model = modelMapper.findByIdForUpdate(modelId);
        if (model == null
                || !"EMBEDDING".equals(model.getModelType())
                || !Boolean.TRUE.equals(model.getEnabled())
                || !Boolean.TRUE.equals(model.getProviderEnabled())
                || model.getMaxInputTokens() == null) {
            throw new BizException(ErrorCode.BAD_REQUEST, "请选择已启用且厂商可用的向量模型");
        }
        return toSummary(model);
    }

    @Override
    public ResolvedEmbeddingModel resolveEnabledEmbeddingModel(long modelId) {
        LlmModelEntity model = modelMapper.findById(modelId);
        if (model == null
                || !Boolean.TRUE.equals(model.getEnabled())
                || !"EMBEDDING".equals(model.getModelType())
                || model.getEmbeddingDimension() == null) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "向量模型不可用");
        }
        LlmProviderEntity provider = providerMapper.findById(model.getProviderId());
        if (provider == null
                || !Boolean.TRUE.equals(provider.getEnabled())
                || !"OPENAI".equals(provider.getProtocol())) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "向量模型厂商不可用或协议不支持");
        }
        int timeout = provider.getTimeoutSeconds() != null && provider.getTimeoutSeconds() > 0
                ? provider.getTimeoutSeconds()
                : DEFAULT_TIMEOUT_SECONDS;
        int maxInputTokens = model.getMaxInputTokens() != null ? model.getMaxInputTokens() : 0;
        return new ResolvedEmbeddingModel(
                model.getId(),
                provider.getId(),
                provider.getBaseUrl(),
                cryptoService.decrypt(provider.getApiKeyEncrypted()),
                decryptHeaders(provider.getExtraHeadersEnc(), "向量模型请求头配置无效"),
                model.getModelCode(),
                model.getEmbeddingDimension(),
                maxInputTokens,
                timeout
        );
    }

    @Override
    public String checkChatModelReady(long modelId, boolean requireTools) {
        LlmModelEntity model = modelMapper.findById(modelId);
        String error = chatModelError(model, requireTools);
        if (error != null) {
            return error;
        }
        LlmProviderEntity provider = providerMapper.findById(model.getProviderId());
        if (provider == null || !Boolean.TRUE.equals(provider.getEnabled())) {
            return "模型所属厂商不存在或已禁用";
        }
        return null;
    }

    @Override
    public ResolvedChatModel resolveEnabledChatModel(long modelId, boolean requireTools) {
        LlmModelEntity model = modelMapper.findById(modelId);
        String error = chatModelError(model, requireTools);
        if (error != null) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, error);
        }
        LlmProviderEntity provider = providerMapper.findById(model.getProviderId());
        if (provider == null || !Boolean.TRUE.equals(provider.getEnabled())) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "模型所属厂商不存在或已禁用");
        }
        LlmProtocol protocol = LlmProtocol.fromCode(provider.getProtocol());
        int timeout = provider.getTimeoutSeconds() != null && provider.getTimeoutSeconds() > 0
                ? provider.getTimeoutSeconds()
                : DEFAULT_TIMEOUT_SECONDS;
        return new ResolvedChatModel(
                model.getId(),
                provider.getId(),
                protocol,
                provider.getBaseUrl(),
                cryptoService.decrypt(provider.getApiKeyEncrypted()),
                decryptHeaders(provider.getExtraHeadersEnc(), "模型厂商额外请求头配置无效"),
                model.getModelCode(),
                model.getContextWindow(),
                model.getMaxOutputTokens(),
                timeout,
                Boolean.TRUE.equals(model.getSupportTools()),
                Boolean.TRUE.equals(model.getSupportReasoning())
        );
    }

    private static String chatModelError(LlmModelEntity model, boolean requireTools) {
        if (model == null || !"CHAT".equals(model.getModelType()) || !Boolean.TRUE.equals(model.getEnabled())) {
            return "Agent 须绑定已启用的对话模型";
        }
        if (requireTools && !Boolean.TRUE.equals(model.getSupportTools())) {
            return "知识库工具检索需要支持工具调用的对话模型";
        }
        return null;
    }

    private Map<String, String> decryptHeaders(String encrypted, String invalidMessage) {
        if (encrypted == null || encrypted.isBlank()) {
            return Map.of();
        }
        String plain = cryptoService.decrypt(encrypted);
        try {
            Map<String, String> parsed = objectMapper.readValue(plain, new TypeReference<>() {});
            return parsed == null ? Map.of() : parsed;
        } catch (RuntimeException ex) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, invalidMessage);
        }
    }

    private static ModelSummary toSummary(LlmModelEntity e) {
        return new ModelSummary(
                e.getId(),
                e.getProviderId(),
                e.getProviderName(),
                e.getProviderProtocol(),
                Boolean.TRUE.equals(e.getProviderEnabled()),
                e.getModelCode(),
                e.getDisplayName(),
                e.getModelType(),
                e.getContextWindow(),
                e.getMaxOutputTokens(),
                e.getEmbeddingDimension(),
                e.getMaxInputTokens(),
                Boolean.TRUE.equals(e.getSupportTools()),
                Boolean.TRUE.equals(e.getSupportReasoning()),
                Boolean.TRUE.equals(e.getEnabled())
        );
    }
}
