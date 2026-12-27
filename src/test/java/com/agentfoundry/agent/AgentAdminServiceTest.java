package com.agentfoundry.agent;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.knowledge.KnowledgeBaseDirectory;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.ModelSummary;
import com.agentfoundry.mcp.McpServerDirectory;
import org.springframework.context.ApplicationEventPublisher;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Optional;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class AgentAdminServiceTest {

    @Mock
    private LlmModelDirectory modelDirectory;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private AgentUsageGuard usageGuard;
    @Mock
    private ApplicationEventPublisher events;
    @Mock
    private AgentMcpBindingMapper bindingMapper;
    @Mock
    private McpServerDirectory mcpServerDirectory;
    @Mock
    private KnowledgeBaseDirectory knowledgeBaseDirectory;

    private AgentAdminService agentAdminService;

    @BeforeEach
    void setUp() {
        agentAdminService = new AgentAdminService(
                agentMapper,
                modelDirectory,
                bindingMapper,
                mcpServerDirectory,
                knowledgeBaseDirectory,
                new ObjectMapper(),
                List.of(usageGuard),
                events
        );
    }

    @Test
    void enablingAgentResumesItsEnabledChannels() {
        var agent = new AgentEntity();
        agent.setId(1L);
        agent.setEnabled(false);
        when(agentMapper.findById(1L)).thenReturn(agent);
        agentAdminService.toggleEnabled(1L, true);
        verify(events).publishEvent(new AgentEnabled(1L));
    }

    @Test
    void refusesDeletingBoundAgent() {
        when(agentMapper.findById(1L)).thenReturn(new AgentEntity());
        doThrow(new BizException(ErrorCode.CONFLICT, "请先解除渠道与该 Agent 的绑定"))
                .when(usageGuard).ensureCanDelete(1L);
        assertThatThrownBy(() -> agentAdminService.delete(1L)).isInstanceOf(BizException.class);
    }

    @Test
    void deselectingEveryToolRemainsDenyAllAfterSavingAndReloading() {
        var agent = new AgentEntity();
        agent.setId(1L);
        when(agentMapper.findById(1L)).thenReturn(agent);
        when(mcpServerDirectory.exists(2L)).thenReturn(true);
        when(bindingMapper.insert(any())).thenAnswer(call -> {
            AgentMcpBindingEntity saved = call.getArgument(0);
            when(bindingMapper.findByAgentId(1L)).thenReturn(List.of(saved));
            return 1;
        });
        var allowAll = agentAdminService.updateMcpBindings(1L, List.of(new AgentMcpBindingItem(2L, null)));
        assertThat(allowAll.mcpBindings().getFirst().allowedTools()).isNull();

        var updated = agentAdminService.updateMcpBindings(1L, List.of(new AgentMcpBindingItem(2L, List.of())));
        assertThat(updated.mcpBindings().getFirst().allowedTools()).isEmpty();
    }

    @Test
    void knowledgeBindingsRejectDisabledOrMissingBasesAndCanBeCleared() {
        var existing = new AgentEntity();
        existing.setId(1L);
        existing.setKnowledgeBaseIds(new Long[]{3L});
        when(agentMapper.findById(1L)).thenReturn(existing);
        when(agentMapper.update(existing)).thenReturn(1);
        when(modelDirectory.findModelForUpdate(5L)).thenReturn(Optional.of(chatModel(5L, true)));
        when(agentMapper.findBoundKnowledgeBaseIds(1L)).thenReturn(List.of(3L));
        when(knowledgeBaseDirectory.lockBindableBases(List.of(3L, 4L), java.util.Set.of(3L))).thenReturn(List.of(3L));
        assertThatThrownBy(() -> agentAdminService.update(1L, agentWithKnowledge(List.of(3L, 4L))))
                .isInstanceOf(BizException.class).hasMessageContaining("知识库");
        agentAdminService.update(1L, agentWithKnowledge(List.of()));
        verify(agentMapper).deleteKnowledgeBindings(1L);
        when(modelDirectory.findModelForUpdate(5L)).thenReturn(Optional.of(
                new ModelSummary(5L, 1L, "p", "OPENAI", true, "embed", "Embed", "EMBEDDING",
                        4000, null, 2, 4000, false, false, true)));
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
        when(modelDirectory.findModelForUpdate(5L)).thenReturn(Optional.of(chatModel(5L, false)));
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

        when(modelDirectory.findModelForUpdate(5L)).thenReturn(Optional.of(chatModel(5L, true)));

        assertThatThrownBy(() -> agentAdminService.create(new SaveAgentRequest(
                "TooManyStepsAgent", null, "NATIVE", null, 5L, "You are helpful",
                null, null, 31, 180, 8000, 20, true, null, null, null, null, null, null
        )))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.BAD_REQUEST);
    }

    private static ModelSummary chatModel(long id, boolean supportTools) {
        return new ModelSummary(id, 1L, "p", "OPENAI", true, "gpt", "GPT", "CHAT",
                128000, 4096, null, null, supportTools, false, true);
    }
}
