package com.agentfoundry.knowledge;

import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.gateway.EmbeddingClient;
import com.agentfoundry.gateway.LlmApiException;
import com.agentfoundry.persistence.entity.LlmModelEntity;
import com.agentfoundry.persistence.entity.LlmProviderEntity;
import com.agentfoundry.persistence.mapper.LlmModelMapper;
import com.agentfoundry.persistence.mapper.LlmProviderMapper;
import org.springframework.stereotype.Service;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;

@Service
public class EmbeddingService {

    private final LlmModelMapper models;
    private final LlmProviderMapper providers;
    private final CryptoService crypto;
    private final ObjectMapper mapper;
    private final EmbeddingClient client;

    public EmbeddingService(LlmModelMapper models, LlmProviderMapper providers, CryptoService crypto,
                            ObjectMapper mapper, EmbeddingClient client) {
        this.models = models;
        this.providers = providers;
        this.crypto = crypto;
        this.mapper = mapper;
        this.client = client;
    }

    public List<float[]> embed(long modelId, List<String> inputs, CancellationToken token, int timeoutSeconds) {
        if (token.isCancelled() || timeoutSeconds <= 0) {
            throw new BizException(ErrorCode.UPSTREAM_ERROR, "向量请求已取消或超时");
        }
        if (inputs == null || inputs.isEmpty() || inputs.stream().anyMatch(text -> text == null || text.isBlank())) {
            throw new BizException(ErrorCode.BAD_REQUEST, "向量输入不得为空");
        }
        LlmModelEntity model = models.findById(modelId);
        if (model == null || !Boolean.TRUE.equals(model.getEnabled()) || !"EMBEDDING".equals(model.getModelType())
                || model.getEmbeddingDimension() == null) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "向量模型不可用");
        }
        LlmProviderEntity provider = providers.findById(model.getProviderId());
        if (provider == null || !Boolean.TRUE.equals(provider.getEnabled()) || !"OPENAI".equals(provider.getProtocol())) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "向量模型厂商不可用或协议不支持");
        }
        int timeout = Math.min(timeoutSeconds, provider.getTimeoutSeconds() == null ? 120 : provider.getTimeoutSeconds());
        EmbeddingClient.Request request = new EmbeddingClient.Request(provider.getBaseUrl(),
                crypto.decrypt(provider.getApiKeyEncrypted()), decryptHeaders(provider.getExtraHeadersEnc()),
                model.getModelCode(), inputs, timeout);
        try {
            List<float[]> vectors = client.embed(request, token).vectors();
            if (vectors.size() != inputs.size() || vectors.stream().anyMatch(v -> v.length != model.getEmbeddingDimension())) {
                throw new BizException(ErrorCode.UPSTREAM_ERROR, "返回的向量数量或维度与配置不匹配");
            }
            return vectors;
        } catch (LlmApiException ex) {
            throw new BizException(ErrorCode.UPSTREAM_ERROR, ex.safeMessage());
        }
    }

    private Map<String, String> decryptHeaders(String encrypted) {
        if (encrypted == null || encrypted.isBlank()) {
            return Map.of();
        }
        String plain = crypto.decrypt(encrypted);
        try {
            return mapper.readValue(plain, new TypeReference<>() {});
        } catch (RuntimeException ex) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "向量模型请求头配置无效");
        }
    }
}
