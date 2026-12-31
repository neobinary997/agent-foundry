package com.agentfoundry.agent;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.knowledge.KnowledgeBaseDirectory;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.ModelSummary;
import com.agentfoundry.mcp.McpServerDirectory;
import com.agentfoundry.skill.SkillDirectory;
import org.springframework.context.ApplicationEventPublisher;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class AgentAdminServiceTest {

    @Mock
    private LlmModelDirectory modelDirectory;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private AgentBindings channelBindings;
    @Mock
    private ApplicationEventPublisher events;
    @Mock
    private AgentMcpBindingMapper bindingMapper;
    @Mock
    private McpServerDirectory mcpServerDirectory;
    @Mock
    private KnowledgeBaseDirectory knowledgeBaseDirectory;

    @Mock
    private SkillDirectory skills;

    private AgentAdminService agentAdminService;

    @BeforeEach
    void setUp() {
        agentAdminService = new AgentAdminService(
                agentMapper,
                modelDirectory,
                bindingMapper,
                mcpServerDirectory,
                knowledgeBaseDirectory, skills,
                new ObjectMapper(),
                channelBindings,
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
    void deletingAgentDetachesChannelsAndRemovesItsOwnBindings() {
        when(agentMapper.findById(1L)).thenReturn(new AgentEntity());
        when(channelBindings.count(1L)).thenReturn(2L);
        assertThat(agentAdminService.bindingCount(1L)).isEqualTo(2);
        when(agentMapper.deleteById(1L)).thenReturn(1);
        agentAdminService.delete(1L);
        verify(channelBindings).detachAll(1L);
        verify(bindingMapper).deleteByAgentId(1L);
        verify(agentMapper).deleteKnowledgeBindings(1L);
    }

    @Test
    void deselectingEveryToolRemainsDenyAllAfterSavingAndReloading() {
        var agent = new AgentEntity();
        agent.setId(1L);
        when(agentMapper.findById(1L)).thenReturn(agent);
        when(agentMapper.lockForBinding(1L)).thenReturn(1L);
        when(mcpServerDirectory.lockForBinding(Set.of(2L))).thenReturn(Set.of(2L));
        when(bindingMapper.insertBatch(any())).thenAnswer(call -> {
            List<AgentMcpBindingEntity> saved = call.getArgument(0);
            when(bindingMapper.findByAgentId(1L)).thenReturn(saved);
            return 1;
        });
        var allowAll = agentAdminService.updateMcpBindings(1L, List.of(new AgentMcpBindingItem(2L, null)));
        assertThat(allowAll.mcpBindings().getFirst().allowedTools()).isNull();

        var updated = agentAdminService.updateMcpBindings(1L, List.of(new AgentMcpBindingItem(2L, List.of())));
        assertThat(updated.mcpBindings().getFirst().allowedTools()).isEmpty();
    }

    @Test
    void validatesAllBindingsBeforeDeletingAndInsertsInOneBatch() {
        var agent = new AgentEntity();
        agent.setId(1L);
        when(agentMapper.findById(1L)).thenReturn(agent);
        var bindings = List.of(new AgentMcpBindingItem(2L, null), new AgentMcpBindingItem(3L, List.of("read")));
        when(agentMapper.lockForBinding(1L)).thenReturn(1L);
        when(mcpServerDirectory.lockForBinding(Set.of(2L, 3L)))
                .thenReturn(Set.of(2L), Set.of(2L, 3L));
        assertThatThrownBy(() -> agentAdminService.updateMcpBindings(1L, bindings))
                .isInstanceOf(BizException.class).hasMessageContaining("id=3");
        verify(bindingMapper, never()).deleteByAgentId(1L);

        agentAdminService.updateMcpBindings(1L, bindings);
        verify(bindingMapper).insertBatch(org.mockito.ArgumentMatchers.argThat(rows -> rows.size() == 2
                && rows.get(0).getAllowedToolsJson() == null
                && "[\"read\"]".equals(rows.get(1).getAllowedToolsJson())));
    }

    @Test
    void summaryAndFilteredPageUseLightweightModelLookups() {
        var model = chatModel(5L, true);
        when(modelDirectory.findIdsByDisplayName("gpt")).thenReturn(List.of(5L));
        when(agentMapper.findSummaries(true, "gpt", List.of(5L))).thenReturn(List.of(
                new AgentMapper.SummaryRow(1L, "助手", null, true, 5L, 3, 4, 10, 20)));
        when(modelDirectory.findModelsByIds(List.of(5L))).thenReturn(Map.of(5L, model));
        assertThat(agentAdminService.summaries(" GPT ", true)).containsExactly(
                new AgentAdminService.Summary(1L, "助手", null, true, true, "gpt", "GPT", 3, 4, 10, 20));
        verify(bindingMapper, never()).findByAgentIds(any());

        when(agentMapper.countFiltered(true, "gpt", List.of(5L))).thenReturn(25L);
        var agent = new AgentEntity();
        agent.setId(1L);
        agent.setModelId(5L);
        when(agentMapper.findPage(true, "gpt", List.of(5L), 20, 20L)).thenReturn(List.of(agent));
        var page = agentAdminService.page(" GPT ", true, 2, 20);
        assertThat(page.total()).isEqualTo(25);
        assertThat(page.items()).hasSize(1);
        assertThat(page.items().getFirst().modelAvailable()).isTrue();
        assertThat(agentAdminService.page("gpt", true, Integer.MAX_VALUE, 100).items()).isEmpty();
        assertThatThrownBy(() -> agentAdminService.page(null, null, 1, 101)).isInstanceOf(BizException.class);
    }

    @Test
    void knowledgeBindingsRejectDisabledOrMissingBasesAndCanBeCleared() {
        var existing = new AgentEntity();
        existing.setId(1L);
        existing.setKnowledgeBaseIds(new Long[]{3L});
        when(agentMapper.lockForBinding(1L)).thenReturn(1L);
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

    @Test
    void lowEffortIsOptInAndRequiresReasoningAndOpenAiProtocol() {
        var request = new SaveAgentRequest("助手", null, "NATIVE", "{\"reasoningEffort\":\"low\"}", 5L, "请回答",
                null, null, 10, 180, 8000, 20, true, null, null, 3, 0.5, 2000, null, null);
        var existing = new AgentEntity();
        existing.setId(1L);
        when(agentMapper.lockForBinding(1L)).thenReturn(1L);
        when(agentMapper.findById(1L)).thenReturn(existing);
        when(agentMapper.update(existing)).thenReturn(1);
        var anthropic = new ModelSummary(5L, 1L, "p", "ANTHROPIC", true, "model", "model", "CHAT",
                128000, 4096, null, null, true, true, true);
        var supported = new ModelSummary(5L, 1L, "p", "OPENAI", true, "model", "model", "CHAT",
                128000, 4096, null, null, true, true, true);
        when(modelDirectory.findModelForUpdate(5L)).thenReturn(Optional.of(chatModel(5L, true)))
                .thenReturn(Optional.of(anthropic)).thenReturn(Optional.of(supported));
        for (int i = 0; i < 2; i++) {
            assertThatThrownBy(() -> agentAdminService.update(1L, request))
                    .isInstanceOf(BizException.class).hasMessageContaining("低推理强度");
        }
        var directory = new DefaultAgentDirectory(agentMapper, bindingMapper, knowledgeBaseDirectory, skills, new ObjectMapper());
        assertThat(directory.findRuntimeSpec(1L).orElseThrow().lowReasoningEffort()).isFalse();
        agentAdminService.update(1L, request);
        assertThat(directory.findRuntimeSpec(1L).orElseThrow().lowReasoningEffort()).isTrue();
    }

    @Test
    void runtimeConfigRejectsMalformedOrUnsupportedEffortWithoutEchoingContent() {
        var mapper = new ObjectMapper();
        assertThat(NativeRuntimeConfig.lowReasoningEffort(mapper, "{\"unrelated\":1}")).isFalse();
        for (String config : List.of("private", "[]", "{\"reasoningEffort\":\"private\"}", "{\"reasoningEffort\":1}")) {
            assertThatThrownBy(() -> NativeRuntimeConfig.lowReasoningEffort(mapper, config))
                    .isInstanceOf(BizException.class).hasMessageNotContaining("private");
        }
    }

    private SaveAgentRequest agentWithKnowledge(List<Long> ids) {
        return agentWithKnowledge(ids, null);
    }

    private SaveAgentRequest agentWithKnowledge(List<Long> ids, String mode) {
        return new SaveAgentRequest("助手", null, "NATIVE", null, 5L, "请回答",
                null, null, 10, 180, 8000, 20, true, null, ids, 3, 0.5, 2000, mode, null);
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
        when(agentMapper.lockForBinding(1L)).thenReturn(1L);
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
                null, null, 10, 180, 8000, 20, true, null, null, null, null, null, null, null
        )))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.BAD_REQUEST);

        assertThatThrownBy(() -> agentAdminService.create(new SaveAgentRequest(
                "TooManyStepsAgent", null, "NATIVE", null, 5L, "You are helpful",
                null, null, 31, 180, 8000, 20, true, null, null, null, null, null, null, null
        )))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.BAD_REQUEST);
    }

    @Test
    void rechecksDisabledSkillBindingAfterConcurrentDetach() {
        var stale = new AgentEntity();
        stale.setId(1L);
        stale.setSkillIds(new Long[]{9L});
        var detached = new AgentEntity();
        detached.setId(1L);
        var current = new java.util.concurrent.atomic.AtomicReference<>(stale);
        when(agentMapper.lockForBinding(1L)).thenAnswer(invocation -> {
            current.set(detached); // The preceding editor has committed and released the Agent row.
            return 1L;
        });
        when(agentMapper.findById(1L)).thenAnswer(invocation -> current.get());
        when(agentMapper.update(any())).thenReturn(1);
        when(modelDirectory.findModelForUpdate(5L)).thenReturn(Optional.of(chatModel(5L, true)));
        org.mockito.Mockito.doThrow(new BizException(ErrorCode.BAD_REQUEST, "已停用"))
                .when(skills).lockForBinding(List.of(9L), Set.of());
        var request = new SaveAgentRequest("助手", null, null, null, 5L, "回答", null, null, 5,
                null, null, null, true, null, null, null, null, null, null, List.of(9L));
        assertThatThrownBy(() -> agentAdminService.update(1L, request)).hasMessageContaining("已停用");
        verify(agentMapper, never()).insertSkills(1L, List.of(9L));
    }

    @Test
    void skillBindingsRequireToolsAndEnoughSteps() {
        when(modelDirectory.findModelForUpdate(5L)).thenReturn(Optional.of(chatModel(5L, false)));
        for (int steps : List.of(1, 2)) {
            var request = new SaveAgentRequest("助手", null, null, null, 5L, "回答", null, null, steps,
                    null, null, null, true, null, null, null, null, null, null, List.of(1L));
            assertThatThrownBy(() -> agentAdminService.create(request)).isInstanceOf(BizException.class)
                    .hasMessageContaining(steps == 1 ? "至少" : "支持工具调用");
        }
    }

    private static ModelSummary chatModel(long id, boolean supportTools) {
        return new ModelSummary(id, 1L, "p", "OPENAI", true, "gpt", "GPT", "CHAT",
                128000, 4096, null, null, supportTools, false, true);
    }
}
