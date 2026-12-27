package com.agentfoundry.llm;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.gateway.EmbeddingClient;
import com.agentfoundry.gateway.LlmClient;
import com.agentfoundry.gateway.LlmClientRegistry;
import com.agentfoundry.gateway.LlmProtocol;
import com.agentfoundry.gateway.LlmResponse;
import com.agentfoundry.knowledge.EmbeddingService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.*;

class EmbeddingModelTest {
    private final LlmProviderMapper providers = mock(LlmProviderMapper.class);
    private final LlmModelMapper models = mock(LlmModelMapper.class);
    private final AtomicBoolean referencedByKnowledge = new AtomicBoolean(false);
    private final AtomicBoolean referencedByAgent = new AtomicBoolean(false);
    private final ModelUsageGuard guard = new ModelUsageGuard() {
        @Override
        public void ensureCanDelete(long modelId) {
            if (referencedByAgent.get()) {
                throw new BizException(ErrorCode.CONFLICT, "该模型已被 Agent 引用");
            }
            if (referencedByKnowledge.get()) {
                throw new BizException(ErrorCode.CONFLICT, "该模型被知识库或重建任务引用，请先解除引用");
            }
        }

        @Override
        public void ensureCanChangeType(long modelId) {
            if (referencedByAgent.get()) {
                throw new BizException(ErrorCode.CONFLICT, "该模型已被 Agent 引用，无法切换类型");
            }
        }

        @Override
        public void ensureCanMutateEmbedding(long modelId, boolean providerChanged) {
            if (referencedByKnowledge.get()) {
                throw new BizException(ErrorCode.CONFLICT,
                        providerChanged ? "该厂商的向量模型已被知识库引用，请创建新厂商并重建索引后再切换地址"
                                : "向量模型已被知识库引用，请创建新模型并在知识库中重建索引");
            }
        }
    };
    private final LlmClient chat = mock(LlmClient.class);
    private final EmbeddingClient embeddings = mock(EmbeddingClient.class);
    private final CryptoService crypto = new CryptoService("0123456789abcdef0123456789abcdef");
    private final ObjectMapper json = new ObjectMapper();
    private final ModelAdminService modelAdmin = new ModelAdminService(models, providers, List.of(guard));
    private final DefaultLlmModelDirectory directory = new DefaultLlmModelDirectory(models, providers, crypto, json);
    private final EmbeddingService service = new EmbeddingService(directory, embeddings);
    private final LlmModelEntity model = new LlmModelEntity();
    private final LlmProviderEntity provider = new LlmProviderEntity();
    private ProviderAdminService providerAdmin;

    @BeforeEach
    void prepare() {
        referencedByKnowledge.set(false);
        referencedByAgent.set(false);
        provider.setId(2L);
        provider.setBaseUrl("https://example.com");
        provider.setProtocol("OPENAI");
        provider.setEnabled(true);
        provider.setApiKeyEncrypted(crypto.encrypt("secret"));
        provider.setTimeoutSeconds(15);
        provider.setExtraHeadersEnc(crypto.encrypt("{\"trace\":\"private\"}"));
        model.setId(3L);
        model.setProviderId(2L);
        model.setModelCode("embed");
        model.setModelType("EMBEDDING");
        model.setEmbeddingDimension(2);
        model.setContextWindow(512);
        model.setEnabled(true);
        when(providers.findById(2L)).thenReturn(provider);
        when(providers.findByIdForUpdate(2L)).thenReturn(provider);
        when(models.findById(3L)).thenReturn(model);
        when(models.findByIdForUpdate(3L)).thenReturn(model);
        when(chat.protocol()).thenReturn(LlmProtocol.OPENAI);
        providerAdmin = new ProviderAdminService(providers, models, crypto,
                new LlmClientRegistry(List.of(chat)), embeddings, json, List.of(guard));
    }

    private static SaveModelRequest save(String type, Integer dimension, Integer maxInputTokens) {
        return new SaveModelRequest(2L, "embed", "model", null, 4096, true, true, true,
                type, dimension, maxInputTokens);
    }

    @Test
    void legacyChatDefaultsAndVectorCapabilitiesAreMutuallyExclusive() {
        when(models.insert(any())).thenAnswer(invocation -> {
            LlmModelEntity row = invocation.getArgument(0);
            row.setId(10L);
            when(models.findById(10L)).thenReturn(row);
            return 1;
        });
        var result = modelAdmin.create(save(null, null, null));
        assertThat(result.modelType()).isEqualTo("CHAT");
        assertThat(result.contextWindow()).isEqualTo(128000);
        assertThat(result.maxInputTokens()).isNull();
        assertThat(result.supportTools()).isTrue();
        var embedding = modelAdmin.create(save("EMBEDDING", 2, 512));
        assertThat(embedding.embeddingDimension()).isEqualTo(2);
        assertThat(embedding.maxInputTokens()).isEqualTo(512);
        assertThat(embedding.maxOutputTokens()).isNull();
        assertThat(embedding.supportTools()).isFalse();
        assertThat(embedding.supportReasoning()).isFalse();
        modelAdmin.list(2L, null, true, "embedding");
        verify(models).findAll(2L, null, true, "EMBEDDING");
    }

    @Test
    void validatesDimensionsInputLimitModelTypeAndProtocol() {
        for (var request : List.of(save("EMBEDDING", null, 32), save("EMBEDDING", 16001, 32),
                save("EMBEDDING", 32, null), save("UNKNOWN", 32, 32))) {
            assertThatThrownBy(() -> modelAdmin.create(request)).isInstanceOf(BizException.class);
        }
        provider.setProtocol("ANTHROPIC");
        assertThatThrownBy(() -> modelAdmin.create(save("EMBEDDING", 2, 512)))
                .isInstanceOf(BizException.class).hasMessageContaining("OpenAI");
        verify(models, never()).insert(any());
    }

    @Test
    void cannotChangeEmbeddingSpaceBehindActiveOrPendingKnowledgeReferences() {
        referencedByKnowledge.set(true);
        when(models.lockEmbeddingIdsByProvider(2L)).thenReturn(List.of(3L));
        assertThatThrownBy(() -> modelAdmin.update(3L, save("EMBEDDING", 3, 512)))
                .isInstanceOf(BizException.class).hasMessageContaining("重建索引");
        assertThatThrownBy(() -> modelAdmin.update(3L, save("CHAT", null, null)))
                .isInstanceOf(BizException.class).hasMessageContaining("重建索引");
        assertThatThrownBy(() -> modelAdmin.delete(3L)).isInstanceOf(BizException.class)
                .hasMessageContaining("知识库");
        assertThatThrownBy(() -> providerAdmin.update(2L, new UpdateProviderRequest(
                "provider", "OPENAI", "https://another.example.com", null, null, null, null, true, null)))
                .isInstanceOf(BizException.class).hasMessageContaining("重建索引");
        verify(models, never()).update(any());
        verify(models, never()).deleteById(any());
        verify(providers, never()).update(any());
    }

    @Test
    void cannotConvertAgentModelToEmbedding() {
        model.setModelType("CHAT");
        referencedByAgent.set(true);
        assertThatThrownBy(() -> modelAdmin.update(3L, save("EMBEDDING", 2, 512)))
                .isInstanceOf(BizException.class).hasMessageContaining("Agent");
        verify(models, never()).update(any());
    }

    @Test
    void connectivityUsesSavedTypeOrManualTypeAndChecksActualDimension() {
        when(embeddings.embed(any(), any())).thenReturn(
                new EmbeddingClient.Result(List.of(new float[]{1, 2}), 2));
        var result = providerAdmin.testConnectivity(2L, new TestProviderRequest(3L, null, "CHAT"));
        assertThat(result.success()).isTrue();
        assertThat(result.modelType()).isEqualTo("EMBEDDING");
        assertThat(result.embeddingDimension()).isEqualTo(2);
        assertThat(result.promptTokens()).isEqualTo(2);
        assertThat(result.replyPreview()).isNull();
        assertThat(json.writeValueAsString(result)).doesNotContain("secret", "private", "vectors");
        model.setEmbeddingDimension(3);
        var mismatch = providerAdmin.testConnectivity(2L, new TestProviderRequest(3L, null, null));
        assertThat(mismatch.success()).isFalse();
        assertThat(mismatch.embeddingDimension()).isEqualTo(2);
        var manual = providerAdmin.testConnectivity(2L, new TestProviderRequest(null, "manual", "EMBEDDING"));
        assertThat(manual.success()).isTrue();
        verify(embeddings, times(3)).embed(any(), any());
        when(chat.streamChat(any(), any(), any())).thenReturn(new LlmResponse("OK", null, null, "stop", null));
        var chatResult = providerAdmin.testConnectivity(2L, new TestProviderRequest(null, "manual", null));
        assertThat(chatResult.modelType()).isEqualTo("CHAT");
        assertThat(chatResult.replyPreview()).isEqualTo("OK");
    }

    @Test
    void embeddingServiceResolvesCredentialsAndHonorsTimeoutAndDimension() {
        var token = new CancellationToken();
        when(embeddings.embed(any(), eq(token))).thenReturn(
                new EmbeddingClient.Result(List.of(new float[]{1f, 2f}), null));
        assertThat(service.embed(3L, List.of("text"), token, 25).getFirst()).containsExactly(1f, 2f);
        var request = ArgumentCaptor.forClass(EmbeddingClient.Request.class);
        verify(embeddings).embed(request.capture(), eq(token));
        assertThat(request.getValue().apiKey()).isEqualTo("secret");
        assertThat(request.getValue().extraHeaders()).containsEntry("trace", "private");
        assertThat(request.getValue().timeoutSeconds()).isEqualTo(15);
        model.setEmbeddingDimension(4);
        assertThatThrownBy(() -> service.embed(3L, List.of("text"), token, 3))
                .isInstanceOfSatisfying(BizException.class,
                        ex -> assertThat(ex.errorCode()).isEqualTo(ErrorCode.UPSTREAM_ERROR));
    }

    @Test
    void disabledWrongTypeOrCancelledNeverCallsProvider() {
        var token = new CancellationToken();
        provider.setEnabled(false);
        assertThatThrownBy(() -> service.embed(3L, List.of("text"), token, 10)).isInstanceOf(BizException.class);
        provider.setEnabled(true);
        model.setEnabled(false);
        assertThatThrownBy(() -> service.embed(3L, List.of("text"), token, 10)).isInstanceOf(BizException.class);
        model.setEnabled(true);
        model.setModelType("CHAT");
        assertThatThrownBy(() -> service.embed(3L, List.of("text"), token, 10)).isInstanceOf(BizException.class);
        model.setModelType("EMBEDDING");
        token.cancel();
        assertThatThrownBy(() -> service.embed(3L, List.of("text"), token, 10)).isInstanceOf(BizException.class);
        verifyNoInteractions(embeddings);
    }
}
