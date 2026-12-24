package com.agentfoundry.admin.service;

import com.agentfoundry.admin.dto.AgentMcpBindingItem;
import com.agentfoundry.admin.dto.AgentMcpBindingView;
import com.agentfoundry.admin.dto.AgentView;
import com.agentfoundry.admin.dto.SaveAgentRequest;
import com.agentfoundry.channel.ChannelChanged;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.mcp.ToolAllowlist;
import com.agentfoundry.persistence.entity.AgentEntity;
import com.agentfoundry.persistence.entity.AgentMcpBindingEntity;
import com.agentfoundry.persistence.mapper.AgentMapper;
import com.agentfoundry.persistence.mapper.AgentMcpBindingMapper;
import com.agentfoundry.persistence.mapper.ChannelMapper;
import org.springframework.context.ApplicationEventPublisher;
import com.agentfoundry.persistence.mapper.LlmModelMapper;
import com.agentfoundry.persistence.mapper.McpServerMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

@Service
public class AgentAdminService {

    private static final String RUNTIME_NATIVE = "NATIVE";
    private static final int DEFAULT_MAX_STEPS = 10;
    private static final int DEFAULT_RUN_TIMEOUT_SECONDS = 180;
    private static final int DEFAULT_TOOL_RESULT_MAX_CHARS = 8000;
    private static final int DEFAULT_HISTORY_WINDOW_SIZE = 20;

    private final AgentMapper agentMapper;
    private final LlmModelMapper modelMapper;
    private final AgentMcpBindingMapper bindingMapper;
    private final McpServerMapper mcpServerMapper;
    private final ObjectMapper objectMapper;
    private final ChannelMapper channels;
    private final ApplicationEventPublisher events;

    public AgentAdminService(
            AgentMapper agentMapper,
            LlmModelMapper modelMapper,
            AgentMcpBindingMapper bindingMapper,
            McpServerMapper mcpServerMapper,
            ObjectMapper objectMapper,
            ChannelMapper channels,
            ApplicationEventPublisher events
    ) {
        this.agentMapper = agentMapper;
        this.modelMapper = modelMapper;
        this.bindingMapper = bindingMapper;
        this.mcpServerMapper = mcpServerMapper;
        this.objectMapper = objectMapper;
        this.channels = channels;
        this.events = events;
    }

    public List<AgentView> list(String keyword, Boolean enabled) {
        String normalizedKeyword = keyword != null && !keyword.isBlank() ? keyword.trim() : null;
        List<AgentEntity> agents = agentMapper.findAll(normalizedKeyword, enabled);
        if (agents.isEmpty()) {
            return List.of();
        }
        List<Long> agentIds = agents.stream().map(AgentEntity::getId).toList();
        Map<Long, List<AgentMcpBindingView>> bindingsByAgent = loadBindingsGrouped(agentIds);
        return agents.stream()
                .map(agent -> AgentView.from(agent, bindingsByAgent.getOrDefault(agent.getId(), List.of())))
                .toList();
    }

    public AgentView getById(Long id) {
        AgentEntity agent = requireAgent(id);
        return AgentView.from(agent, loadBindingsForAgent(id));
    }

    @Transactional
    public AgentView create(SaveAgentRequest req) {
        String name = req.name().trim();
        if (agentMapper.findByName(name) != null) {
            throw new BizException(ErrorCode.CONFLICT, "Agent 名称已存在: " + name);
        }

        String runtimeType = validateRuntimeType(req.runtimeType());
        AgentEntity entity = new AgentEntity();
        configureKnowledge(entity, req);
        validateModelBinding(runtimeType, req.modelId(), entity.usesKnowledgeTool());
        int maxSteps = validateMaxSteps(req.maxSteps());
        validateMcpBindings(req.mcpBindings());

        entity.setName(name);
        entity.setDescription(trimToNull(req.description()));
        entity.setRuntimeType(runtimeType);
        entity.setRuntimeConfigJson(trimToNull(req.runtimeConfigJson()));
        entity.setModelId(req.modelId());
        entity.setSystemPrompt(req.systemPrompt().trim());
        entity.setTemperature(req.temperature());
        entity.setMaxTokens(req.maxTokens());
        entity.setMaxSteps(maxSteps);
        entity.setRunTimeoutSeconds(req.runTimeoutSeconds() != null ? req.runTimeoutSeconds() : DEFAULT_RUN_TIMEOUT_SECONDS);
        entity.setToolResultMaxChars(req.toolResultMaxChars() != null ? req.toolResultMaxChars() : DEFAULT_TOOL_RESULT_MAX_CHARS);
        entity.setHistoryWindowSize(req.historyWindowSize() != null ? req.historyWindowSize() : DEFAULT_HISTORY_WINDOW_SIZE);
        entity.setEnabled(req.enabled() == null || req.enabled());

        agentMapper.insert(entity);
        if (req.knowledgeBaseIds() != null) replaceKnowledge(entity.getId(), req.knowledgeBaseIds());
        if (req.mcpBindings() != null) {
            replaceBindings(entity.getId(), req.mcpBindings());
        }
        return AgentView.from(requireAgent(entity.getId()), loadBindingsForAgent(entity.getId()));
    }

    @Transactional
    public AgentView update(Long id, SaveAgentRequest req) {
        AgentEntity existing = requireAgent(id);
        String name = req.name().trim();
        AgentEntity duplicate = agentMapper.findByName(name);
        if (duplicate != null && !duplicate.getId().equals(id)) {
            throw new BizException(ErrorCode.CONFLICT, "Agent 名称已存在: " + name);
        }

        String runtimeType = validateRuntimeType(req.runtimeType());
        configureKnowledge(existing, req);
        validateModelBinding(runtimeType, req.modelId(), existing.usesKnowledgeTool());
        int maxSteps = req.maxSteps() != null ? validateMaxSteps(req.maxSteps()) : existing.getMaxSteps();
        if (req.mcpBindings() != null) {
            validateMcpBindings(req.mcpBindings());
        }

        existing.setName(name);
        existing.setDescription(trimToNull(req.description()));
        existing.setRuntimeType(runtimeType);
        existing.setRuntimeConfigJson(trimToNull(req.runtimeConfigJson()));
        existing.setModelId(req.modelId());
        existing.setSystemPrompt(req.systemPrompt().trim());
        existing.setTemperature(req.temperature());
        existing.setMaxTokens(req.maxTokens());
        existing.setMaxSteps(maxSteps);
        if (req.runTimeoutSeconds() != null) {
            existing.setRunTimeoutSeconds(req.runTimeoutSeconds());
        }
        if (req.toolResultMaxChars() != null) {
            existing.setToolResultMaxChars(req.toolResultMaxChars());
        }
        if (req.historyWindowSize() != null) {
            existing.setHistoryWindowSize(req.historyWindowSize());
        }
        boolean wasEnabled = Boolean.TRUE.equals(existing.getEnabled());
        if (req.enabled() != null) {
            existing.setEnabled(req.enabled());
        }

        if (agentMapper.update(existing) == 0) {
            throw new BizException(ErrorCode.NOT_FOUND, "Agent 已被删除");
        }
        if (req.knowledgeBaseIds() != null) replaceKnowledge(id, req.knowledgeBaseIds());
        if (!wasEnabled && Boolean.TRUE.equals(existing.getEnabled())) {
            resumeChannels(id);
        }
        if (req.mcpBindings() != null) {
            replaceBindings(id, req.mcpBindings());
        }
        return AgentView.from(requireAgent(id), loadBindingsForAgent(id));
    }

    @Transactional
    public AgentView updateMcpBindings(Long id, List<AgentMcpBindingItem> bindings) {
        requireAgent(id);
        validateMcpBindings(bindings);
        replaceBindings(id, bindings == null ? List.of() : bindings);
        return AgentView.from(requireAgent(id), loadBindingsForAgent(id));
    }

    @Transactional
    public AgentView toggleEnabled(Long id, boolean enabled) {
        boolean wasEnabled = Boolean.TRUE.equals(requireAgent(id).getEnabled());
        agentMapper.updateEnabled(id, enabled);
        if (enabled && !wasEnabled) {
            resumeChannels(id);
        }
        return AgentView.from(requireAgent(id), loadBindingsForAgent(id));
    }

    @Transactional
    public void delete(Long id) {
        requireAgent(id);
        if (channels.countByAgentId(id) > 0) {
            throw new BizException(ErrorCode.CONFLICT, "请先解除渠道与该 Agent 的绑定");
        }
        agentMapper.deleteById(id);
        bindingMapper.deleteByAgentId(id);
        agentMapper.deleteKnowledgeBindings(id);
    }

    private void configureKnowledge(AgentEntity agent, SaveAgentRequest req) {
        // Omitted bindings and mode retain their previous values. An empty list explicitly unbinds all bases.
        if (req.knowledgeBaseIds() != null) agent.setKnowledgeBaseIds(req.knowledgeBaseIds().toArray(Long[]::new));
        if (req.knowledgeMode() != null) {
            if (!"AUTO".equals(req.knowledgeMode()) && !"TOOL".equals(req.knowledgeMode())) {
                throw new BizException(ErrorCode.BAD_REQUEST, "知识库检索模式仅支持 AUTO 或 TOOL");
            }
            agent.setKnowledgeMode(req.knowledgeMode());
        }
        if (req.knowledgeTopK() != null) agent.setKnowledgeTopK(req.knowledgeTopK());
        if (req.knowledgeMinScore() != null) agent.setKnowledgeMinScore(req.knowledgeMinScore());
        if (req.knowledgeMaxChars() != null) agent.setKnowledgeMaxChars(req.knowledgeMaxChars());
    }

    private void replaceKnowledge(Long id, List<Long> ids) {
        if (!ids.isEmpty() && agentMapper.lockKnowledgeBases(id, ids).size() != ids.size()) {
            throw new BizException(ErrorCode.BAD_REQUEST, "知识库不存在、已停用或绑定重复");
        }
        agentMapper.deleteKnowledgeBindings(id);
        if (!ids.isEmpty()) agentMapper.insertKnowledgeBindings(id, ids);
    }

    private void resumeChannels(Long agentId) {
        for (var channel : channels.findByAgentId(agentId)) {
            if (Boolean.TRUE.equals(channel.getEnabled())) {
                events.publishEvent(new ChannelChanged(channel.getId(), false));
            }
        }
    }

    private void validateMcpBindings(List<AgentMcpBindingItem> bindings) {
        if (bindings == null || bindings.isEmpty()) {
            return;
        }
        Set<Long> seenIds = new LinkedHashSet<>();
        for (AgentMcpBindingItem item : bindings) {
            if (item == null || item.mcpServerId() == null) {
                throw new BizException(ErrorCode.BAD_REQUEST, "MCP 绑定项缺少 mcpServerId");
            }
            if (!seenIds.add(item.mcpServerId())) {
                throw new BizException(ErrorCode.BAD_REQUEST, "重复绑定了同一个 MCP 服务: id=" + item.mcpServerId());
            }
            if (mcpServerMapper.findById(item.mcpServerId()) == null) {
                throw new BizException(ErrorCode.BAD_REQUEST, "绑定的 MCP 服务不存在: id=" + item.mcpServerId());
            }
        }
    }

    private void replaceBindings(Long agentId, List<AgentMcpBindingItem> bindings) {
        bindingMapper.deleteByAgentId(agentId);
        if (bindings == null || bindings.isEmpty()) {
            return;
        }
        for (AgentMcpBindingItem item : bindings) {
            AgentMcpBindingEntity entity = new AgentMcpBindingEntity();
            entity.setAgentId(agentId);
            entity.setMcpServerId(item.mcpServerId());
            if (item.allowedTools() != null) {
                List<String> cleaned = item.allowedTools().stream()
                        .filter(name -> name != null && !name.isBlank())
                        .map(String::trim)
                        .distinct()
                        .toList();
                entity.setAllowedToolsJson(objectMapper.writeValueAsString(cleaned));
            }
            bindingMapper.insert(entity);
        }
    }

    private List<AgentMcpBindingView> loadBindingsForAgent(Long agentId) {
        return bindingMapper.findByAgentId(agentId).stream()
                .map(this::toBindingView)
                .toList();
    }

    private Map<Long, List<AgentMcpBindingView>> loadBindingsGrouped(List<Long> agentIds) {
        Map<Long, List<AgentMcpBindingView>> grouped = new LinkedHashMap<>();
        List<AgentMcpBindingEntity> all = bindingMapper.findByAgentIds(agentIds);
        if (all == null) {
            return grouped;
        }
        for (AgentMcpBindingEntity entity : all) {
            grouped.computeIfAbsent(entity.getAgentId(), ignored -> new ArrayList<>())
                    .add(toBindingView(entity));
        }
        return grouped;
    }

    private AgentMcpBindingView toBindingView(AgentMcpBindingEntity entity) {
        List<String> allowedTools = ToolAllowlist.parse(objectMapper, entity.getAllowedToolsJson());
        return new AgentMcpBindingView(
                entity.getMcpServerId(),
                entity.getMcpServerName(),
                entity.getMcpServerTransportType(),
                entity.getMcpServerSyncStatus(),
                Boolean.TRUE.equals(entity.getMcpServerEnabled()),
                allowedTools
        );
    }

    private String validateRuntimeType(String raw) {
        String normalized = (raw == null || raw.isBlank()) ? RUNTIME_NATIVE : raw.trim().toUpperCase();
        if (!RUNTIME_NATIVE.equals(normalized)) {
            throw new BizException(ErrorCode.BAD_REQUEST, "一期仅支持 NATIVE 执行引擎");
        }
        return normalized;
    }

    private void validateModelBinding(String runtimeType, Long modelId, boolean requiresKnowledgeTool) {
        if (RUNTIME_NATIVE.equals(runtimeType)) {
            if (modelId == null) {
                throw new BizException(ErrorCode.BAD_REQUEST, "NATIVE 模式必须绑定一个具体模型");
            }
            var model = modelMapper.findByIdForUpdate(modelId);
            if (model == null) {
                throw new BizException(ErrorCode.BAD_REQUEST, "绑定的模型不存在: modelId=" + modelId);
            }
            if (!"CHAT".equals(model.getModelType())) {
                throw new BizException(ErrorCode.BAD_REQUEST, "Agent 只能绑定对话模型");
            }
            if (requiresKnowledgeTool && !Boolean.TRUE.equals(model.getSupportTools())) {
                throw new BizException(ErrorCode.BAD_REQUEST, "知识库工具检索需要支持工具调用的对话模型");
            }
        }
    }

    private int validateMaxSteps(Integer maxSteps) {
        int value = maxSteps != null ? maxSteps : DEFAULT_MAX_STEPS;
        if (value < 1 || value > 30) {
            throw new BizException(ErrorCode.BAD_REQUEST, "maxSteps 允许配置范围为 1 ~ 30");
        }
        return value;
    }

    private AgentEntity requireAgent(Long id) {
        AgentEntity entity = agentMapper.findById(id);
        if (entity == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "Agent 不存在: id=" + id);
        }
        return entity;
    }

    private static String trimToNull(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        return value.trim();
    }
}
