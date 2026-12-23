package com.agentfoundry.admin.service;

import com.agentfoundry.admin.dto.AgentMcpBindingItem;
import com.agentfoundry.admin.dto.ProviderView;
import com.agentfoundry.admin.dto.SaveAgentRequest;
import com.agentfoundry.admin.dto.SaveModelRequest;
import com.agentfoundry.admin.dto.UpdateProviderRequest;
import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.gateway.LlmClientRegistry;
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

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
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
        when(providerMapper.findById(2L)).thenReturn(existing);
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
        when(providerMapper.findById(10L)).thenReturn(provider);
        when(modelMapper.findByProviderAndCode(10L, "deepseek-chat")).thenReturn(new LlmModelEntity());

        assertThatThrownBy(() -> modelAdminService.create(new SaveModelRequest(
                10L, "deepseek-chat", "DeepSeek-V3", 128000, null, true, false, true
        )))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.CONFLICT);

        LlmModelEntity model = new LlmModelEntity();
        model.setId(20L);
        when(modelMapper.findById(20L)).thenReturn(model);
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
    void agentCreateValidatesNativeModelAndMaxStepsBounds() {
        when(agentMapper.findByName(any())).thenReturn(null);

        assertThatThrownBy(() -> agentAdminService.create(new SaveAgentRequest(
                "NoModelAgent", null, "NATIVE", null, null, "You are helpful",
                null, null, 10, 180, 8000, 20, true, null
        )))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.BAD_REQUEST);

        LlmModelEntity model = new LlmModelEntity();
        model.setId(5L);
        when(modelMapper.findById(5L)).thenReturn(model);

        assertThatThrownBy(() -> agentAdminService.create(new SaveAgentRequest(
                "TooManyStepsAgent", null, "NATIVE", null, 5L, "You are helpful",
                null, null, 31, 180, 8000, 20, true, null
        )))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.BAD_REQUEST);
    }
}
