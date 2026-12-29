package com.agentfoundry.llm;

import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.gateway.EmbeddingClient;
import com.agentfoundry.gateway.LlmClientRegistry;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import tools.jackson.databind.ObjectMapper;

import java.security.SecureRandom;
import java.util.Base64;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class LlmAdminServiceTest {

    @Mock
    private LlmProviderMapper providerMapper;
    @Mock
    private LlmModelMapper modelMapper;
    @Mock
    private ModelUsageGuard usageGuard;

    private CryptoService cryptoService;
    private ProviderAdminService providerAdminService;
    private ModelAdminService modelAdminService;

    @BeforeEach
    void setUp() {
        byte[] key = new byte[32];
        new SecureRandom().nextBytes(key);
        cryptoService = new CryptoService(Base64.getEncoder().encodeToString(key));
        providerAdminService = new ProviderAdminService(
                providerMapper,
                modelMapper,
                cryptoService,
                new LlmClientRegistry(List.of()),
                mock(EmbeddingClient.class),
                new ObjectMapper(),
                List.of(usageGuard)
        );
        modelAdminService = new ModelAdminService(modelMapper, providerMapper, List.of(usageGuard));
    }

    @Test
    void summaryListsUseNarrowQueriesAndPreserveFilters() {
        var provider = new ProviderAdminService.Summary(1L);
        var model = new ModelAdminService.Summary(2L, true, false, "CHAT");
        when(providerMapper.findSummaries("demo", "OPENAI", true)).thenReturn(List.of(provider));
        when(modelMapper.findSummaries(1L, "test", true, "CHAT")).thenReturn(List.of(model));
        assertThat(providerAdminService.summaries(" demo ", "OPENAI", true)).containsExactly(provider);
        assertThat(modelAdminService.summaries(1L, " test ", true, "chat")).containsExactly(model);
    }

    @Test
    void providerUpdateWithBlankApiKeyPreservesOriginalCiphertext() {
        String originalEncrypted = cryptoService.encrypt("sk-original-1234");
        LlmProviderEntity existing = new LlmProviderEntity();
        existing.setId(1L);
        existing.setName("DeepSeek");
        existing.setProtocol("OPENAI");
        existing.setBaseUrl("https://api.deepseek.com");
        existing.setApiKeyEncrypted(originalEncrypted);
        existing.setApiKeyMasked("sk-****1234");
        existing.setTimeoutSeconds(120);
        existing.setEnabled(true);

        when(providerMapper.findByIdForUpdate(1L)).thenReturn(existing);
        when(providerMapper.findById(1L)).thenReturn(existing);
        when(providerMapper.findByName("DeepSeek Prod")).thenReturn(null);

        ProviderView updated = providerAdminService.update(1L, new UpdateProviderRequest(
                "DeepSeek Prod",
                "OPENAI",
                "https://api.deepseek.com/",
                "",
                null,
                false,
                90,
                true,
                "Updated"
        ));

        ArgumentCaptor<LlmProviderEntity> captor = ArgumentCaptor.forClass(LlmProviderEntity.class);
        verify(providerMapper).update(captor.capture());
        assertThat(captor.getValue().getApiKeyEncrypted()).isEqualTo(originalEncrypted);
        assertThat(captor.getValue().getApiKeyMasked()).isEqualTo("sk-****1234");
        assertThat(captor.getValue().getBaseUrl()).isEqualTo("https://api.deepseek.com");
        assertThat(updated.apiKeyMasked()).isEqualTo("sk-****1234");
    }

    @Test
    void providerDeleteBlockedWhenModelsExist() {
        LlmProviderEntity existing = new LlmProviderEntity();
        existing.setId(2L);
        when(providerMapper.findByIdForUpdate(2L)).thenReturn(existing);
        when(modelMapper.countByProviderId(2L)).thenReturn(3L);

        assertThatThrownBy(() -> providerAdminService.delete(2L))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.CONFLICT);
    }

    @Test
    void modelCreateRejectsDuplicateCodeAndDeleteBlockedWhenReferencedByAgent() {
        LlmProviderEntity provider = new LlmProviderEntity();
        provider.setId(10L);
        when(providerMapper.findByIdForUpdate(10L)).thenReturn(provider);
        when(modelMapper.findByProviderAndCode(10L, "deepseek-chat")).thenReturn(new LlmModelEntity());

        assertThatThrownBy(() -> modelAdminService.create(new SaveModelRequest(
                10L, "deepseek-chat", "DeepSeek-V3", 128000, null, true, false, true, null, null, null
        )))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.CONFLICT);

        LlmModelEntity model = new LlmModelEntity();
        model.setId(20L);
        when(modelMapper.findByIdForUpdate(20L)).thenReturn(model);
        doThrow(new BizException(ErrorCode.CONFLICT, "该模型已被 1 个 Agent 引用"))
                .when(usageGuard).ensureCanDelete(20L);

        assertThatThrownBy(() -> modelAdminService.delete(20L))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.CONFLICT);
    }
}
