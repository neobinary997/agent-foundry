package com.agentfoundry.llm;

import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.crypto.MaskingUtils;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.gateway.EmbeddingClient;
import com.agentfoundry.gateway.LlmApiException;
import com.agentfoundry.gateway.LlmClient;
import com.agentfoundry.gateway.LlmClientRegistry;
import com.agentfoundry.gateway.LlmMessage;
import com.agentfoundry.gateway.LlmProtocol;
import com.agentfoundry.gateway.LlmRequest;
import com.agentfoundry.gateway.LlmResponse;
import com.agentfoundry.gateway.LlmStreamHandler;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.net.URI;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicLong;

@Service
public class ProviderAdminService {

    private static final int DEFAULT_TIMEOUT_SECONDS = 120;
    private static final int TEST_MAX_TIMEOUT_SECONDS = 30;
    private static final int TEST_MAX_TOKENS = 16;

    private final LlmProviderMapper providerMapper;
    private final LlmModelMapper modelMapper;
    private final CryptoService cryptoService;
    private final LlmClientRegistry llmClientRegistry;
    private final EmbeddingClient embeddingClient;
    private final ObjectMapper objectMapper;
    private final List<ModelUsageGuard> usageGuards;

    public ProviderAdminService(
            LlmProviderMapper providerMapper,
            LlmModelMapper modelMapper,
            CryptoService cryptoService,
            LlmClientRegistry llmClientRegistry,
            EmbeddingClient embeddingClient,
            ObjectMapper objectMapper
    ) {
        this(providerMapper, modelMapper, cryptoService, llmClientRegistry, embeddingClient, objectMapper, List.of());
    }

    @Autowired
    public ProviderAdminService(
            LlmProviderMapper providerMapper,
            LlmModelMapper modelMapper,
            CryptoService cryptoService,
            LlmClientRegistry llmClientRegistry,
            EmbeddingClient embeddingClient,
            ObjectMapper objectMapper,
            List<ModelUsageGuard> usageGuards
    ) {
        this.providerMapper = providerMapper;
        this.modelMapper = modelMapper;
        this.cryptoService = cryptoService;
        this.llmClientRegistry = llmClientRegistry;
        this.embeddingClient = embeddingClient;
        this.objectMapper = objectMapper;
        this.usageGuards = usageGuards == null ? List.of() : List.copyOf(usageGuards);
    }

    public record Summary(long id) {}

    public List<Summary> summaries(String keyword, String protocol, Boolean enabled) {
        String normalizedProtocol = null;
        if (protocol != null && !protocol.isBlank()) {
            normalizedProtocol = parseProtocol(protocol).name();
        }
        String normalizedKeyword = keyword != null && !keyword.isBlank() ? keyword.trim() : null;
        return providerMapper.findSummaries(normalizedKeyword, normalizedProtocol, enabled);
    }

    public List<ProviderView> list(String keyword, String protocol, Boolean enabled) {
        String normalizedProtocol = null;
        if (protocol != null && !protocol.isBlank()) {
            normalizedProtocol = parseProtocol(protocol).name();
        }
        String normalizedKeyword = keyword != null && !keyword.isBlank() ? keyword.trim() : null;
        return providerMapper.findAll(normalizedKeyword, normalizedProtocol, enabled).stream()
                .map(ProviderView::from)
                .toList();
    }

    public ProviderView getById(Long id) {
        return ProviderView.from(requireProvider(id));
    }

    @Transactional
    public ProviderView create(CreateProviderRequest req) {
        String name = req.name().trim();
        LlmProtocol protocol = parseProtocol(req.protocol());
        String baseUrl = validateBaseUrl(req.baseUrl());

        if (providerMapper.findByName(name) != null) {
            throw new BizException(ErrorCode.CONFLICT, "厂商名称已存在: " + name);
        }

        String rawKey = req.apiKey().trim();
        LlmProviderEntity entity = new LlmProviderEntity();
        entity.setName(name);
        entity.setProtocol(protocol.name());
        entity.setBaseUrl(baseUrl);
        entity.setApiKeyEncrypted(cryptoService.encrypt(rawKey));
        entity.setApiKeyMasked(MaskingUtils.maskApiKey(rawKey));
        entity.setExtraHeadersEnc(encryptExtraHeaders(req.extraHeaders()));
        entity.setTimeoutSeconds(req.timeoutSeconds() != null ? req.timeoutSeconds() : DEFAULT_TIMEOUT_SECONDS);
        entity.setEnabled(req.enabled() == null || req.enabled());
        entity.setRemark(trimToNull(req.remark()));

        providerMapper.insert(entity);
        return ProviderView.from(requireProvider(entity.getId()));
    }

    @Transactional
    public ProviderView update(Long id, UpdateProviderRequest req) {
        LlmProviderEntity existing = lockProvider(id);
        String name = req.name().trim();
        LlmProtocol protocol = parseProtocol(req.protocol());
        String baseUrl = validateBaseUrl(req.baseUrl());

        LlmProviderEntity duplicate = providerMapper.findByName(name);
        if (duplicate != null && !duplicate.getId().equals(id)) {
            throw new BizException(ErrorCode.CONFLICT, "厂商名称已存在: " + name);
        }

        if (protocol != LlmProtocol.OPENAI || !existing.getBaseUrl().equals(baseUrl)) {
            List<Long> embeddings = modelMapper.lockEmbeddingIdsByProvider(id);
            if (protocol != LlmProtocol.OPENAI && !embeddings.isEmpty()) {
                throw new BizException(ErrorCode.CONFLICT, "该厂商包含向量模型，须保留 OpenAI 兼容协议");
            }
            for (Long modelId : embeddings) {
                for (ModelUsageGuard guard : usageGuards) {
                    guard.ensureCanMutateEmbedding(modelId, true);
                }
            }
        }
        existing.setName(name);
        existing.setProtocol(protocol.name());
        existing.setBaseUrl(baseUrl);

        if (req.apiKey() != null && !req.apiKey().isBlank()) {
            String rawKey = req.apiKey().trim();
            existing.setApiKeyEncrypted(cryptoService.encrypt(rawKey));
            existing.setApiKeyMasked(MaskingUtils.maskApiKey(rawKey));
        }

        if (Boolean.TRUE.equals(req.clearExtraHeaders())) {
            existing.setExtraHeadersEnc(null);
        } else if (req.extraHeaders() != null) {
            existing.setExtraHeadersEnc(encryptExtraHeaders(req.extraHeaders()));
        }

        existing.setTimeoutSeconds(req.timeoutSeconds() != null ? req.timeoutSeconds() : existing.getTimeoutSeconds());
        if (req.enabled() != null) {
            existing.setEnabled(req.enabled());
        }
        existing.setRemark(trimToNull(req.remark()));

        providerMapper.update(existing);
        return ProviderView.from(requireProvider(id));
    }

    @Transactional
    public ProviderView toggleEnabled(Long id, boolean enabled) {
        requireProvider(id);
        providerMapper.updateEnabled(id, enabled);
        return ProviderView.from(requireProvider(id));
    }

    @Transactional
    public void delete(Long id) {
        lockProvider(id);
        long modelCount = modelMapper.countByProviderId(id);
        if (modelCount > 0) {
            throw new BizException(
                    ErrorCode.CONFLICT,
                    "该厂商下仍存在 " + modelCount + " 个关联模型，请先删除关联模型后再删除厂商"
            );
        }
        providerMapper.deleteById(id);
    }

    public ProviderTestResult testConnectivity(Long id, TestProviderRequest req) {
        return testConnectivity(id, req, CancellationToken.none());
    }

    public ProviderTestResult testConnectivity(Long id, TestProviderRequest req, CancellationToken cancellationToken) {
        CancellationToken token = cancellationToken != null ? cancellationToken : CancellationToken.none();
        LlmProviderEntity provider = requireProvider(id);
        LlmProtocol protocol = parseProtocol(provider.getProtocol());
        TestModel model = resolveTestModel(id, req);
        String modelCode = model.code();

        String apiKey = cryptoService.decrypt(provider.getApiKeyEncrypted());
        Map<String, String> extraHeaders = decryptExtraHeaders(provider.getExtraHeadersEnc());
        int timeoutSeconds = Math.min(
                provider.getTimeoutSeconds() != null ? provider.getTimeoutSeconds() : DEFAULT_TIMEOUT_SECONDS,
                TEST_MAX_TIMEOUT_SECONDS
        );

        if ("EMBEDDING".equals(model.type())) {
            if (protocol != LlmProtocol.OPENAI) {
                throw new BizException(ErrorCode.BAD_REQUEST, "向量模型仅支持 OpenAI 兼容协议");
            }
            return testEmbedding(model, new EmbeddingClient.Request(provider.getBaseUrl(), apiKey,
                    extraHeaders, modelCode, List.of("OK"), timeoutSeconds), token);
        }

        LlmRequest llmRequest = new LlmRequest(
                provider.getBaseUrl(),
                apiKey,
                extraHeaders,
                modelCode,
                null,
                List.of(LlmMessage.user("Reply with OK")),
                List.of(),
                null,
                TEST_MAX_TOKENS,
                timeoutSeconds
        );

        LlmClient client = llmClientRegistry.getClient(protocol);
        long startNanos = System.nanoTime();
        AtomicLong firstDeltaNanos = new AtomicLong(-1L);

        LlmStreamHandler handler = new LlmStreamHandler() {
            @Override
            public void onReasoningDelta(String delta) {
                firstDeltaNanos.compareAndSet(-1L, System.nanoTime());
            }

            @Override
            public void onTextDelta(String delta) {
                firstDeltaNanos.compareAndSet(-1L, System.nanoTime());
            }
        };

        try {
            LlmResponse response = client.streamChat(llmRequest, handler, token);
            long totalMs = nanosToMs(System.nanoTime() - startNanos);
            Long ttftMs = firstDeltaNanos.get() > 0
                    ? nanosToMs(firstDeltaNanos.get() - startNanos)
                    : totalMs;
            String preview = buildPreview(response);
            return new ProviderTestResult(
                    true,
                    modelCode,
                    model.type(),
                    null,
                    ttftMs,
                    totalMs,
                    preview,
                    response.tokenUsage().promptTokens(),
                    response.tokenUsage().completionTokens(),
                    null
            );
        } catch (LlmApiException ex) {
            long totalMs = nanosToMs(System.nanoTime() - startNanos);
            return new ProviderTestResult(
                    false,
                    modelCode,
                    model.type(),
                    null,
                    null,
                    totalMs,
                    null,
                    null,
                    null,
                    ex.safeMessage()
            );
        }
    }

    private ProviderTestResult testEmbedding(TestModel model, EmbeddingClient.Request request, CancellationToken token) {
        long start = System.nanoTime();
        try {
            EmbeddingClient.Result result = embeddingClient.embed(request, token);
            int actual = result.vectors().getFirst().length;
            boolean matches = model.dimension() == null || actual == model.dimension();
            return new ProviderTestResult(matches, model.code(), model.type(), actual, null,
                    nanosToMs(System.nanoTime() - start), null, result.promptTokens(), null,
                    matches ? null : "实际维度 " + actual + " 与配置维度 " + model.dimension() + " 不一致");
        } catch (LlmApiException ex) {
            return new ProviderTestResult(false, model.code(), model.type(), null, null,
                    nanosToMs(System.nanoTime() - start), null, null, null, ex.safeMessage());
        }
    }

    private record TestModel(String code, String type, Integer dimension) {
        static TestModel from(LlmModelEntity model) {
            return new TestModel(model.getModelCode(), model.getModelType(), model.getEmbeddingDimension());
        }
    }

    private TestModel resolveTestModel(Long providerId, TestProviderRequest req) {
        if (req != null && req.modelId() != null) {
            LlmModelEntity model = modelMapper.findById(req.modelId());
            if (model == null || !model.getProviderId().equals(providerId)) {
                throw new BizException(ErrorCode.BAD_REQUEST, "所选测试模型不存在或不属于当前厂商");
            }
            return TestModel.from(model);
        }
        if (req != null && req.modelCode() != null && !req.modelCode().isBlank()) {
            return new TestModel(req.modelCode().trim(), ModelAdminService.parseType(req.modelType()), null);
        }
        List<LlmModelEntity> models = modelMapper.findAll(providerId, null, true, null);
        if (!models.isEmpty()) {
            return TestModel.from(models.getFirst());
        }
        throw new BizException(ErrorCode.BAD_REQUEST, "请先为该厂商添加模型或在测试请求中指定 modelCode");
    }

    private LlmProviderEntity lockProvider(Long id) {
        LlmProviderEntity entity = providerMapper.findByIdForUpdate(id);
        if (entity == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "模型厂商不存在: id=" + id);
        }
        return entity;
    }

    private LlmProviderEntity requireProvider(Long id) {
        LlmProviderEntity entity = providerMapper.findById(id);
        if (entity == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "模型厂商不存在: id=" + id);
        }
        return entity;
    }

    private LlmProtocol parseProtocol(String raw) {
        try {
            return LlmProtocol.fromCode(raw);
        } catch (IllegalArgumentException ex) {
            throw new BizException(ErrorCode.BAD_REQUEST, "不支持的协议类型，仅支持 OPENAI 或 ANTHROPIC");
        }
    }

    private String validateBaseUrl(String raw) {
        String trimmed = raw.trim();
        try {
            URI uri = URI.create(trimmed);
            String scheme = uri.getScheme();
            if (scheme == null || (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme))
                    || uri.getHost() == null || uri.getHost().isBlank()) {
                throw new BizException(ErrorCode.BAD_REQUEST, "Base URL 必须为合法的 http:// 或 https:// 地址");
            }
        } catch (IllegalArgumentException ex) {
            throw new BizException(ErrorCode.BAD_REQUEST, "Base URL 格式非法");
        }
        while (trimmed.endsWith("/")) {
            trimmed = trimmed.substring(0, trimmed.length() - 1);
        }
        return trimmed;
    }

    private String encryptExtraHeaders(Map<String, String> headers) {
        if (headers == null || headers.isEmpty()) {
            return null;
        }
        Map<String, String> cleaned = new LinkedHashMap<>();
        for (Map.Entry<String, String> entry : headers.entrySet()) {
            if (entry.getKey() != null && !entry.getKey().isBlank() && entry.getValue() != null) {
                cleaned.put(entry.getKey().trim(), entry.getValue());
            }
        }
        if (cleaned.isEmpty()) {
            return null;
        }
        return cryptoService.encrypt(objectMapper.writeValueAsString(cleaned));
    }

    private Map<String, String> decryptExtraHeaders(String encrypted) {
        if (encrypted == null || encrypted.isBlank()) {
            return Map.of();
        }
        String json = cryptoService.decrypt(encrypted);
        return objectMapper.readValue(json, new TypeReference<>() {});
    }

    private static String buildPreview(LlmResponse response) {
        String content = !response.text().isBlank() ? response.text() : response.reasoningContent();
        if (content == null || content.isBlank()) {
            return "(模型返回空文本)";
        }
        String normalized = content.trim();
        return normalized.length() > 200 ? normalized.substring(0, 200) + "..." : normalized;
    }

    private static long nanosToMs(long nanos) {
        return Math.max(1L, nanos / 1_000_000L);
    }

    private static String trimToNull(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        return value.trim();
    }
}
