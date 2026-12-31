package com.agentfoundry.agent;

import com.agentfoundry.common.api.PageResult;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.knowledge.KnowledgeBaseDirectory;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.ModelSummary;
import com.agentfoundry.mcp.McpServerDirectory;
import com.agentfoundry.mcp.McpServerSummary;
import com.agentfoundry.mcp.ToolAllowlist;
import com.agentfoundry.skill.SkillDirectory;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

@Service
public class AgentAdminService {

    private static final String RUNTIME_NATIVE = "NATIVE";
    private static final int DEFAULT_MAX_STEPS = 10;
    private static final int DEFAULT_RUN_TIMEOUT_SECONDS = 180;
    private static final int DEFAULT_TOOL_RESULT_MAX_CHARS = 8000;
    private static final int DEFAULT_HISTORY_WINDOW_SIZE = 20;

    private final AgentMapper agentMapper;
    private final SkillDirectory skills;
    private final LlmModelDirectory modelDirectory;
    private final AgentMcpBindingMapper bindingMapper;
    private final McpServerDirectory mcpServerDirectory;
    private final KnowledgeBaseDirectory knowledgeBaseDirectory;
    private final ObjectMapper objectMapper;
    private final AgentBindings channelBindings;
    private final ApplicationEventPublisher events;

    public AgentAdminService(
            AgentMapper agentMapper,
            LlmModelDirectory modelDirectory,
            AgentMcpBindingMapper bindingMapper,
            McpServerDirectory mcpServerDirectory,
            KnowledgeBaseDirectory knowledgeBaseDirectory,
            SkillDirectory skills,
            ObjectMapper objectMapper,
            AgentBindings channelBindings,
            ApplicationEventPublisher events
    ) {
        this.agentMapper = agentMapper;
        this.skills = skills;
        this.modelDirectory = modelDirectory;
        this.bindingMapper = bindingMapper;
        this.mcpServerDirectory = mcpServerDirectory;
        this.knowledgeBaseDirectory = knowledgeBaseDirectory;
        this.objectMapper = objectMapper;
        this.channelBindings = channelBindings;
        this.events = events;
    }

    public record Summary(long id, String name, String description, boolean enabled, boolean modelAvailable,
                          String modelCode, String modelDisplayName, int knowledgeCount, int mcpCount, int maxSteps, int historyWindowSize) {}

    public List<Summary> summaries(String keyword, Boolean enabled) {
        String normalized = normalizeKeyword(keyword);
        var rows = agentMapper.findSummaries(enabled, normalized, matchingModels(normalized));
        if (rows.isEmpty()) return List.of();
        var models = modelDirectory.findModelsByIds(rows.stream().map(AgentMapper.SummaryRow::modelId)
                .filter(Objects::nonNull).distinct().toList());
        return rows.stream().map(row -> {
            var model = row.modelId() == null ? null : models.get(row.modelId());
            return new Summary(row.id(), row.name(), row.description(), row.enabled(), AgentView.isAvailable(model),
                    model == null ? null : model.modelCode(), model == null ? null : model.displayName(),
                    row.knowledgeCount(), row.mcpCount(), row.maxSteps(), row.historyWindowSize());
        }).toList();
    }

    public PageResult<AgentView> page(String keyword, Boolean enabled, int page, int pageSize) {
        if (page < 1 || pageSize < 1 || pageSize > 100) {
            throw new BizException(ErrorCode.BAD_REQUEST, "页码须为正数，每页最多 100 条");
        }
        String normalized = normalizeKeyword(keyword);
        var modelIds = matchingModels(normalized);
        long total = agentMapper.countFiltered(enabled, normalized, modelIds);
        long offset = (long) (page - 1) * pageSize;
        var rows = offset < total
                ? agentMapper.findPage(enabled, normalized, modelIds, pageSize, offset)
                : List.<AgentEntity>of();
        return new PageResult<>(views(rows), total, page, pageSize);
    }

    private static String normalizeKeyword(String keyword) {
        return keyword == null || keyword.isBlank() ? null : keyword.trim().toLowerCase(Locale.ROOT);
    }

    private List<Long> matchingModels(String keyword) {
        return keyword == null ? List.of() : modelDirectory.findIdsByDisplayName(keyword);
    }

    public List<AgentView> list(String keyword, Boolean enabled) {
        String normalized = normalizeKeyword(keyword);
        return views(normalized == null ? agentMapper.findAll(enabled)
                : agentMapper.findPage(enabled, normalized, matchingModels(normalized), Integer.MAX_VALUE, 0));
    }

    private List<AgentView> views(List<AgentEntity> agents) {
        if (agents.isEmpty()) return List.of();
        List<Long> modelIds = agents.stream()
                .map(AgentEntity::getModelId)
                .filter(Objects::nonNull)
                .distinct()
                .toList();
        Map<Long, ModelSummary> modelMap = modelDirectory.findModelsByIds(modelIds);
        List<Long> agentIds = agents.stream().map(AgentEntity::getId).toList();
        Map<Long, List<AgentMcpBindingView>> bindingsByAgent = loadBindingsGrouped(agentIds);
        return agents.stream()
                .map(agent -> AgentView.from(
                        agent,
                        agent.getModelId() != null ? modelMap.get(agent.getModelId()) : null,
                        bindingsByAgent.getOrDefault(agent.getId(), List.of())))
                .toList();
    }

    public List<AgentMcpBindingView> bindings(Long id) {
        requireAgent(id);
        return loadBindingsForAgent(id);
    }

    public AgentView getById(Long id) {
        return toView(requireAgent(id));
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
        int maxSteps = validateMaxSteps(req.maxSteps());
        validateModelBinding(runtimeType, req.modelId(), entity.usesKnowledgeTool(),
                usesSkills(req.skillIds(), entity, maxSteps), req.runtimeConfigJson());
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
        replaceSkills(entity, req.skillIds());
        if (req.knowledgeBaseIds() != null) replaceKnowledge(entity.getId(), req.knowledgeBaseIds());
        if (req.mcpBindings() != null) {
            replaceBindings(entity.getId(), req.mcpBindings());
        }
        return toView(requireAgent(entity.getId()));
    }

    @Transactional
    public AgentView update(Long id, SaveAgentRequest req) {
        // Read the binding arrays in a fresh statement after any concurrent editor releases the row.
        lockAgent(id);
        AgentEntity existing = requireAgent(id);
        String name = req.name().trim();
        AgentEntity duplicate = agentMapper.findByName(name);
        if (duplicate != null && !duplicate.getId().equals(id)) {
            throw new BizException(ErrorCode.CONFLICT, "Agent 名称已存在: " + name);
        }

        String runtimeType = validateRuntimeType(req.runtimeType());
        configureKnowledge(existing, req);
        int maxSteps = req.maxSteps() != null ? validateMaxSteps(req.maxSteps()) : validateMaxSteps(existing.getMaxSteps());
        validateModelBinding(runtimeType, req.modelId(), existing.usesKnowledgeTool(),
                usesSkills(req.skillIds(), existing, maxSteps), req.runtimeConfigJson());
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
        replaceSkills(existing, req.skillIds());
        if (req.knowledgeBaseIds() != null) replaceKnowledge(id, req.knowledgeBaseIds());
        if (!wasEnabled && Boolean.TRUE.equals(existing.getEnabled())) {
            events.publishEvent(new AgentEnabled(id));
        }
        if (req.mcpBindings() != null) {
            replaceBindings(id, req.mcpBindings());
        }
        return toView(requireAgent(id));
    }

    @Transactional
    public AgentView updateMcpBindings(Long id, List<AgentMcpBindingItem> bindings) {
        lockAgent(id);
        validateMcpBindings(bindings);
        replaceBindings(id, bindings == null ? List.of() : bindings);
        return toView(requireAgent(id));
    }

    @Transactional
    public AgentView toggleEnabled(Long id, boolean enabled) {
        boolean wasEnabled = Boolean.TRUE.equals(requireAgent(id).getEnabled());
        agentMapper.updateEnabled(id, enabled);
        if (enabled && !wasEnabled) {
            events.publishEvent(new AgentEnabled(id));
        }
        return toView(requireAgent(id));
    }

    public long bindingCount(Long id) {
        requireAgent(id);
        return channelBindings.count(id);
    }

    @Transactional
    public void delete(Long id) {
        if (agentMapper.deleteById(id) == 0) {
            throw new BizException(ErrorCode.NOT_FOUND, "Agent 不存在: id=" + id);
        }
        channelBindings.detachAll(id);
        bindingMapper.deleteByAgentId(id);
        agentMapper.deleteKnowledgeBindings(id);
        agentMapper.deleteSkills(id);
    }

    private AgentView toView(AgentEntity entity) {
        ModelSummary model = entity.getModelId() != null
                ? modelDirectory.findModel(entity.getModelId()).orElse(null)
                : null;
        return AgentView.from(entity, model, loadBindingsForAgent(entity.getId()));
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

    private static boolean usesSkills(List<Long> ids, AgentEntity agent, int steps) {
        boolean enabled = ids != null ? !ids.isEmpty() : agent.getSkillIds().length > 0;
        if (enabled && steps < 2) throw new BizException(ErrorCode.BAD_REQUEST, "绑定技能至少需要 2 个推理步骤");
        return enabled;
    }

    private void replaceSkills(AgentEntity agent, List<Long> ids) {
        if (ids == null) return;
        skills.lockForBinding(ids, Set.of(agent.getSkillIds()));
        agentMapper.deleteSkills(agent.getId());
        if (!ids.isEmpty()) agentMapper.insertSkills(agent.getId(), ids);
    }

    private void replaceKnowledge(Long id, List<Long> ids) {
        if (!ids.isEmpty()) {
            Set<Long> alreadyBound = new LinkedHashSet<>(agentMapper.findBoundKnowledgeBaseIds(id));
            if (knowledgeBaseDirectory.lockBindableBases(ids, alreadyBound).size() != ids.size()) {
                throw new BizException(ErrorCode.BAD_REQUEST, "知识库不存在、已停用或绑定重复");
            }
        }
        agentMapper.deleteKnowledgeBindings(id);
        if (!ids.isEmpty()) agentMapper.insertKnowledgeBindings(id, ids);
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
        }
        var servers = mcpServerDirectory.lockForBinding(seenIds);
        for (Long id : seenIds) {
            if (!servers.contains(id)) {
                throw new BizException(ErrorCode.BAD_REQUEST, "绑定的 MCP 服务不存在: id=" + id);
            }
        }
    }

    private void replaceBindings(Long agentId, List<AgentMcpBindingItem> bindings) {
        bindingMapper.deleteByAgentId(agentId);
        if (bindings == null || bindings.isEmpty()) {
            return;
        }
        var rows = new ArrayList<AgentMcpBindingEntity>(bindings.size());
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
            rows.add(entity);
        }
        // Bound the number of JDBC parameters for large binding sets.
        for (int start = 0; start < rows.size(); start += 1000) {
            bindingMapper.insertBatch(rows.subList(start, Math.min(start + 1000, rows.size())));
        }
    }

    private List<AgentMcpBindingView> loadBindingsForAgent(Long agentId) {
        List<AgentMcpBindingEntity> raw = bindingMapper.findByAgentId(agentId);
        if (raw == null || raw.isEmpty()) {
            return List.of();
        }
        Map<Long, McpServerSummary> servers = mcpServerDirectory.findByIds(
                raw.stream().map(AgentMcpBindingEntity::getMcpServerId).distinct().toList());
        return raw.stream().map(b -> toBindingView(b, servers.get(b.getMcpServerId()))).toList();
    }

    private Map<Long, List<AgentMcpBindingView>> loadBindingsGrouped(List<Long> agentIds) {
        Map<Long, List<AgentMcpBindingView>> grouped = new LinkedHashMap<>();
        List<AgentMcpBindingEntity> all = bindingMapper.findByAgentIds(agentIds);
        if (all == null || all.isEmpty()) {
            return grouped;
        }
        Map<Long, McpServerSummary> servers = mcpServerDirectory.findByIds(
                all.stream().map(AgentMcpBindingEntity::getMcpServerId).distinct().toList());
        for (AgentMcpBindingEntity entity : all) {
            grouped.computeIfAbsent(entity.getAgentId(), ignored -> new ArrayList<>())
                    .add(toBindingView(entity, servers.get(entity.getMcpServerId())));
        }
        return grouped;
    }

    private AgentMcpBindingView toBindingView(AgentMcpBindingEntity entity, McpServerSummary server) {
        List<String> allowedTools = ToolAllowlist.parse(objectMapper, entity.getAllowedToolsJson());
        return new AgentMcpBindingView(
                entity.getMcpServerId(),
                server != null ? server.name() : null,
                server != null ? server.transportType() : null,
                server != null ? server.syncStatus() : null,
                server != null && server.enabled(),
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

    private void validateModelBinding(String runtimeType, Long modelId, boolean requiresKnowledgeTool, boolean usesSkills, String config) {
        if (RUNTIME_NATIVE.equals(runtimeType)) {
            if (modelId == null) {
                throw new BizException(ErrorCode.BAD_REQUEST, "NATIVE 模式必须绑定一个具体模型");
            }
            var model = modelDirectory.findModelForUpdate(modelId).orElse(null);
            if (model == null) {
                throw new BizException(ErrorCode.BAD_REQUEST, "绑定的模型不存在: modelId=" + modelId);
            }
            if (!model.isChat()) {
                throw new BizException(ErrorCode.BAD_REQUEST, "Agent 只能绑定对话模型");
            }
            if (NativeRuntimeConfig.lowReasoningEffort(objectMapper, config)
                    && (!"OPENAI".equals(model.providerProtocol()) || !model.supportReasoning())) {
                throw new BizException(ErrorCode.BAD_REQUEST, "低推理强度需要支持推理的 OpenAI 兼容模型");
            }
            if (usesSkills && !model.supportTools()) {
                throw new BizException(ErrorCode.BAD_REQUEST, "技能需要支持工具调用的对话模型");
            }
            if (requiresKnowledgeTool && !model.supportTools()) {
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

    private void lockAgent(Long id) {
        if (agentMapper.lockForBinding(id) == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "Agent 不存在: id=" + id);
        }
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
