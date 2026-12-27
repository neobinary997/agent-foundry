package com.agentfoundry.knowledge;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.gateway.EmbeddingClient;
import com.agentfoundry.gateway.LlmApiException;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.ResolvedEmbeddingModel;
import org.springframework.stereotype.Service;

import java.util.List;

@Service
public class EmbeddingService {

    private final LlmModelDirectory models;
    private final EmbeddingClient client;

    public EmbeddingService(LlmModelDirectory models, EmbeddingClient client) {
        this.models = models;
        this.client = client;
    }

    public List<float[]> embed(long modelId, List<String> inputs, CancellationToken token, int timeoutSeconds) {
        if (token.isCancelled() || timeoutSeconds <= 0) {
            throw new BizException(ErrorCode.UPSTREAM_ERROR, "向量请求已取消或超时");
        }
        if (inputs == null || inputs.isEmpty() || inputs.stream().anyMatch(text -> text == null || text.isBlank())) {
            throw new BizException(ErrorCode.BAD_REQUEST, "向量输入不得为空");
        }
        ResolvedEmbeddingModel model = models.resolveEnabledEmbeddingModel(modelId);
        int timeout = Math.min(timeoutSeconds, model.timeoutSeconds());
        EmbeddingClient.Request request = new EmbeddingClient.Request(
                model.baseUrl(),
                model.apiKey(),
                model.extraHeaders(),
                model.modelCode(),
                inputs,
                timeout
        );
        try {
            List<float[]> vectors = client.embed(request, token).vectors();
            if (vectors.size() != inputs.size() || vectors.stream().anyMatch(v -> v.length != model.dimension())) {
                throw new BizException(ErrorCode.UPSTREAM_ERROR, "返回的向量数量或维度与配置不匹配");
            }
            return vectors;
        } catch (LlmApiException ex) {
            throw new BizException(ErrorCode.UPSTREAM_ERROR, ex.safeMessage());
        }
    }
}
