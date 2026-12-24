package com.agentfoundry.admin.service;

import com.agentfoundry.admin.dto.AgentMcpBindingItem;
import com.agentfoundry.admin.dto.ProviderView;
import com.agentfoundry.admin.dto.SaveAgentRequest;
import com.agentfoundry.admin.dto.SaveMcpServerRequest;
import com.agentfoundry.admin.dto.SaveModelRequest;
import com.agentfoundry.admin.dto.UpdateProviderRequest;
import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.gateway.LlmClientRegistry;
import com.agentfoundry.gateway.EmbeddingClient;
import com.agentfoundry.mcp.McpClientManager;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.persistence.entity.AgentEntity;
import com.agentfoundry.persistence.entity.AgentMcpBindingEntity;
import com.agentfoundry.persistence.entity.LlmModelEntity;
import com.agentfoundry.persistence.entity.LlmProviderEntity;
import com.agentfoundry.persistence.entity.McpServerEntity;
import com.agentfoundry.persistence.mapper.AgentMapper;
import com.agentfoundry.persistence.mapper.ChannelMapper;
import com.agentfoundry.persistence.entity.ChannelEntity;
import com.agentfoundry.channel.ChannelChanged;
import org.springframework.context.ApplicationEventPublisher;
import com.agentfoundry.persistence.mapper.AgentMcpBindingMapper;
import com.agentfoundry.persistence.mapper.LlmModelMapper;
import com.agentfoundry.persistence.mapper.LlmProviderMapper;
import com.agentfoundry.persistence.mapper.McpServerMapper;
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
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class AdminServiceTest {

    @Mock
    private LlmProviderMapper providerMapper;
    @Mock
    private LlmModelMapper modelMapper;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private ChannelMapper channels;
    @Mock
    private ApplicationEventPublisher events;
    @Mock
    private AgentMcpBindingMapper bindingMapper;
    @Mock
    private McpServerMapper mcpServerMapper;

    private CryptoService cryptoService;
    private ProviderAdminService providerAdminService;
    private ModelAdminService modelAdminService;
    private AgentAdminService agentAdminService;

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
                new ObjectMapper()
        );
        modelAdminService = new ModelAdminService(modelMapper, providerMapper, agentMapper);
        agentAdminService = new AgentAdminService(
                agentMapper,
                modelMapper,
                bindingMapper,
                mcpServerMapper,
                new ObjectMapper(), channels, events
        );
    }

    @Test
    void createAndUpdatePersistTrimmedMcpQueryValues() {
        var service = new McpServerAdminService(mcpServerMapper, bindingMapper,
                mock(McpClientManager.class), mock(McpToolRouter.class), cryptoService, new ObjectMapper());
        var saved = new McpServerEntity();
        saved.setId(1L);
        when(mcpServerMapper.insert(any())).thenAnswer(call -> {
            McpServerEntity row = call.getArgument(0);
            row.setId(1L);
            saved.setEndpointUrl(row.getEndpointUrl());
            saved.setTimeoutSeconds(row.getTimeoutSeconds());
            return 1;
        });
        when(mcpServerMapper.findById(1L)).thenReturn(saved);

        var created = service.create(new SaveMcpServerRequest("maps", null, "STREAMABLE_HTTP",
                "https://mcp.amap.com/mcp?key= TEST_ONLY", null, false, null, 30, true));
        assertThat(created.endpointUrl()).isEqualTo("https://mcp.amap.com/mcp?key=TEST_ONLY");

        service.update(1L, new SaveMcpServerRequest("maps", null, "SSE",
                "https://example.com/sse?env=dev &key=  UPDATED", null, false, null, 30, true));
        verify(mcpServerMapper).update(saved);
        assertThat(saved.getEndpointUrl()).isEqualTo("https://example.com/sse?env=dev&key=UPDATED");
    }

    @Test
    void mcpHeaderEditsPreserveUntouchedValuesAndReturnOnlyKeys() {
        var mapper = new ObjectMapper();
        var service = new McpServerAdminService(mcpServerMapper, bindingMapper,
                mock(McpClientManager.class), mock(McpToolRouter.class), cryptoService, mapper);
        var saved = new McpServerEntity();
        saved.setId(1L);
        var original = cryptoService.encrypt("""
                {"Authorization":"saved-value","X-Old":"before","X-Remove":"remove-me"}
                """);
        saved.setAuthHeadersEncrypted(original);
        when(mcpServerMapper.findById(1L)).thenReturn(saved);
        var unchanged = service.update(1L, headerRequest(null, false, null));
        assertThat(saved.getAuthHeadersEncrypted()).isEqualTo(original);
        assertThat(unchanged.authHeaderKeys()).containsExactly("Authorization", "X-Old", "X-Remove");

        var changes = mapper.readValue("""
                {"name":"maps","transportType":"SSE","endpointUrl":"https://example.com/sse",
                 "headerChanges":{"x-old":"updated-value","X-Remove":null,"X-New":"new-value"}}
                """, SaveMcpServerRequest.class);
        var view = service.update(1L, changes);
        assertThat(view.authHeaderKeys()).containsExactlyInAnyOrder("Authorization", "x-old", "X-New");
        assertThat(mapper.writeValueAsString(view)).doesNotContain("saved-value", "updated-value", "new-value");
        assertThat(mapper.readTree(cryptoService.decrypt(saved.getAuthHeadersEncrypted())))
                .isEqualTo(mapper.valueToTree(Map.of("Authorization", "saved-value", "x-old", "updated-value", "X-New", "new-value")));

        service.update(1L, headerRequest(Map.of("X-Only", "replacement"), false, null));
        assertThat(service.getById(1L).authHeaderKeys()).containsExactly("X-Only");
        service.update(1L, headerRequest(null, false, java.util.Collections.singletonMap("X-Only", null)));
        assertThat(saved.getAuthHeadersEncrypted()).isNull();
        service.update(1L, headerRequest(null, false, Map.of("X-New", "added")));
        assertThat(service.getById(1L).authHeaderKeys()).containsExactly("X-New");
        assertThat(service.update(1L, headerRequest(null, true, null)).hasAuthHeaders()).isFalse();
    }

    @Test
    void unreadableMcpHeadersCannotBeSilentlyOverwrittenByPartialEdits() {
        var service = new McpServerAdminService(mcpServerMapper, bindingMapper,
                mock(McpClientManager.class), mock(McpToolRouter.class), cryptoService, new ObjectMapper());
        var saved = new McpServerEntity();
        saved.setAuthHeadersEncrypted("invalid-ciphertext");
        when(mcpServerMapper.findById(1L)).thenReturn(saved);
        assertThat(service.getById(1L).hasAuthHeaders()).isTrue();
        assertThat(service.getById(1L).authHeaderKeys()).isEmpty();
        assertThatThrownBy(() -> service.update(1L, headerRequest(null, false, Map.of("X-New", "sample"))))
                .isInstanceOf(BizException.class);
        assertThat(saved.getAuthHeadersEncrypted()).isEqualTo("invalid-ciphertext");
    }

    private SaveMcpServerRequest headerRequest(Map<String, String> headers, boolean clear, Map<String, String> changes) {
        return new SaveMcpServerRequest("maps", null, "SSE", "https://example.com/sse",
                headers, clear, changes, 30, true);
    }

    @Test
    void enablingAgentResumesItsEnabledChannels() {
        var agent = new AgentEntity();
        agent.setId(1L);
        agent.setEnabled(false);
        var channel = new ChannelEntity();
        channel.setId(2L);
        channel.setEnabled(true);
        when(agentMapper.findById(1L)).thenReturn(agent);
        when(channels.findByAgentId(1L)).thenReturn(List.of(channel));
        agentAdminService.toggleEnabled(1L, true);
        verify(events).publishEvent(new ChannelChanged(2L, false));
    }

    @Test
    void refusesDeletingBoundAgent() {
        when(agentMapper.findById(1L)).thenReturn(new AgentEntity());
        when(channels.countByAgentId(1L)).thenReturn(1L);
        assertThatThrownBy(() -> agentAdminService.delete(1L)).isInstanceOf(BizException.class);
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
        when(agentMapper.countByModelId(20L)).thenReturn(1L);

        assertThatThrownBy(() -> modelAdminService.delete(20L))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.CONFLICT);
    }

    @Test
    void deselectingEveryToolRemainsDenyAllAfterSavingAndReloading() {
        when(agentMapper.findById(1L)).thenReturn(new AgentEntity());
        McpServerEntity server = new McpServerEntity();
        server.setId(2L);
        server.setName("example");
        server.setTransportType("STREAMABLE_HTTP");
        server.setEnabled(true);
        server.setCachedToolsJson("[{\"name\":\"lookup\"}]");
        when(mcpServerMapper.findById(2L)).thenReturn(server);
        when(mcpServerMapper.findByIds(List.of(2L))).thenReturn(List.of(server));
        when(bindingMapper.insert(any())).thenAnswer(call -> {
            AgentMcpBindingEntity saved = call.getArgument(0);
            when(bindingMapper.findByAgentId(1L)).thenReturn(List.of(saved));
            return 1;
        });
        McpToolRouter router = new McpToolRouter(bindingMapper, mcpServerMapper, null, cryptoService, new ObjectMapper());
        agentAdminService.updateMcpBindings(1L, List.of(new AgentMcpBindingItem(2L, null)));
        assertThat(router.buildRegistryForAgent(1L).size()).isOne();

        var updated = agentAdminService.updateMcpBindings(1L, List.of(new AgentMcpBindingItem(2L, List.of())));
        assertThat(router.buildRegistryForAgent(1L).isEmpty()).isTrue();
        assertThat(updated.mcpBindings().getFirst().allowedTools()).isEmpty();
    }

    @Test
    void knowledgeBindingsRejectDisabledOrMissingBasesAndCanBeCleared() {
        var existing = new AgentEntity();
        existing.setId(1L);
        existing.setKnowledgeBaseIds(new Long[]{3L});
        when(agentMapper.findById(1L)).thenReturn(existing);
        when(agentMapper.update(existing)).thenReturn(1);
        var model = new LlmModelEntity();
        when(modelMapper.findByIdForUpdate(5L)).thenReturn(model);
        when(agentMapper.lockKnowledgeBases(1L, List.of(3L, 4L))).thenReturn(List.of(3L));
        assertThatThrownBy(() -> agentAdminService.update(1L, agentWithKnowledge(List.of(3L, 4L))))
                .isInstanceOf(BizException.class).hasMessageContaining("知识库");
        agentAdminService.update(1L, agentWithKnowledge(List.of()));
        verify(agentMapper).deleteKnowledgeBindings(1L);
        model.setModelType("EMBEDDING");
        assertThatThrownBy(() -> agentAdminService.update(1L, agentWithKnowledge(null)))
                .isInstanceOf(BizException.class).hasMessageContaining("对话模型");
    }

    private SaveAgentRequest agentWithKnowledge(List<Long> ids) {
        return agentWithKnowledge(ids, null);
    }

    private SaveAgentRequest agentWithKnowledge(List<Long> ids, String mode) {
        return new SaveAgentRequest("助手", null, "NATIVE", null, 5L, "请回答",
                null, null, 10, 180, 8000, 20, true, null, ids, 3, 0.5, 2000, mode);
    }

    @Test
    void rejectUnknownKnowledgeModeAndRequireCapableModelOnlyWhenBound() {
        assertThatThrownBy(() -> agentAdminService.create(agentWithKnowledge(null, "UNSUPPORTED")))
                .isInstanceOf(BizException.class).hasMessageContaining("检索模式");
        var model = new LlmModelEntity();
        model.setSupportTools(false);
        when(modelMapper.findByIdForUpdate(5L)).thenReturn(model);
        assertThatThrownBy(() -> agentAdminService.create(agentWithKnowledge(List.of(3L), "TOOL")))
                .isInstanceOf(BizException.class).hasMessageContaining("工具调用");

        var existing = new AgentEntity();
        existing.setId(1L);
        existing.setKnowledgeMode("TOOL");
        existing.setKnowledgeBaseIds(new Long[]{3L});
        when(agentMapper.findById(1L)).thenReturn(existing);
        assertThatThrownBy(() -> agentAdminService.update(1L, agentWithKnowledge(null)))
                .isInstanceOf(BizException.class).hasMessageContaining("工具调用");
        when(agentMapper.update(existing)).thenReturn(1);
        var unbound = agentAdminService.update(1L, agentWithKnowledge(List.of()));
        assertThat(unbound.knowledgeMode()).isEqualTo("TOOL");
        assertThat(unbound.knowledgeBaseIds()).isEmpty();
        assertThat(existing.usesKnowledgeTool()).isFalse();
    }

    @Test
    void agentCreateValidatesNativeModelAndMaxStepsBounds() {
        when(agentMapper.findByName(any())).thenReturn(null);

        assertThatThrownBy(() -> agentAdminService.create(new SaveAgentRequest(
                "NoModelAgent", null, "NATIVE", null, null, "You are helpful",
                null, null, 10, 180, 8000, 20, true, null, null, null, null, null, null
        )))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.BAD_REQUEST);

        LlmModelEntity model = new LlmModelEntity();
        model.setId(5L);
        when(modelMapper.findByIdForUpdate(5L)).thenReturn(model);

        assertThatThrownBy(() -> agentAdminService.create(new SaveAgentRequest(
                "TooManyStepsAgent", null, "NATIVE", null, 5L, "You are helpful",
                null, null, 31, 180, 8000, 20, true, null, null, null, null, null, null
        )))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.BAD_REQUEST);
    }
}
