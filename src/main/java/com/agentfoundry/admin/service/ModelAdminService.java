package com.agentfoundry.admin.service;

import com.agentfoundry.admin.dto.ModelView;
import com.agentfoundry.admin.dto.SaveModelRequest;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.persistence.entity.LlmModelEntity;
import com.agentfoundry.persistence.mapper.AgentMapper;
import com.agentfoundry.persistence.mapper.LlmModelMapper;
import com.agentfoundry.persistence.mapper.LlmProviderMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

@Service
public class ModelAdminService {

    private static final int DEFAULT_CONTEXT_WINDOW = 128000;

    private final LlmModelMapper modelMapper;
    private final LlmProviderMapper providerMapper;
    private final AgentMapper agentMapper;

    public ModelAdminService(
            LlmModelMapper modelMapper,
            LlmProviderMapper providerMapper,
            AgentMapper agentMapper
    ) {
        this.modelMapper = modelMapper;
        this.providerMapper = providerMapper;
        this.agentMapper = agentMapper;
    }

    public List<ModelView> list(Long providerId, String keyword, Boolean enabled) {
        String normalizedKeyword = keyword != null && !keyword.isBlank() ? keyword.trim() : null;
        return modelMapper.findAll(providerId, normalizedKeyword, enabled).stream()
                .map(ModelView::from)
                .toList();
    }

    public ModelView getById(Long id) {
        return ModelView.from(requireModel(id));
    }

    @Transactional
    public ModelView create(SaveModelRequest req) {
        requireProviderExists(req.providerId());
        String modelCode = req.modelCode().trim();
        if (modelMapper.findByProviderAndCode(req.providerId(), modelCode) != null) {
            throw new BizException(ErrorCode.CONFLICT, "同一厂商下已存在相同模型标识: " + modelCode);
        }

        LlmModelEntity entity = new LlmModelEntity();
        entity.setProviderId(req.providerId());
        entity.setModelCode(modelCode);
        entity.setDisplayName(req.displayName().trim());
        entity.setContextWindow(req.contextWindow() != null ? req.contextWindow() : DEFAULT_CONTEXT_WINDOW);
        entity.setMaxOutputTokens(req.maxOutputTokens());
        entity.setSupportTools(req.supportTools() == null || req.supportTools());
        entity.setSupportReasoning(Boolean.TRUE.equals(req.supportReasoning()));
        entity.setEnabled(req.enabled() == null || req.enabled());

        modelMapper.insert(entity);
        return ModelView.from(requireModel(entity.getId()));
    }

    @Transactional
    public ModelView update(Long id, SaveModelRequest req) {
        LlmModelEntity existing = requireModel(id);
        requireProviderExists(req.providerId());

        String modelCode = req.modelCode().trim();
        LlmModelEntity duplicate = modelMapper.findByProviderAndCode(req.providerId(), modelCode);
        if (duplicate != null && !duplicate.getId().equals(id)) {
            throw new BizException(ErrorCode.CONFLICT, "同一厂商下已存在相同模型标识: " + modelCode);
        }

        existing.setProviderId(req.providerId());
        existing.setModelCode(modelCode);
        existing.setDisplayName(req.displayName().trim());
        existing.setContextWindow(req.contextWindow() != null ? req.contextWindow() : existing.getContextWindow());
        existing.setMaxOutputTokens(req.maxOutputTokens());
        if (req.supportTools() != null) {
            existing.setSupportTools(req.supportTools());
        }
        if (req.supportReasoning() != null) {
            existing.setSupportReasoning(req.supportReasoning());
        }
        if (req.enabled() != null) {
            existing.setEnabled(req.enabled());
        }

        modelMapper.update(existing);
        return ModelView.from(requireModel(id));
    }

    @Transactional
    public ModelView toggleEnabled(Long id, boolean enabled) {
        requireModel(id);
        modelMapper.updateEnabled(id, enabled);
        return ModelView.from(requireModel(id));
    }

    @Transactional
    public void delete(Long id) {
        requireModel(id);
        long agentCount = agentMapper.countByModelId(id);
        if (agentCount > 0) {
            throw new BizException(
                    ErrorCode.CONFLICT,
                    "该模型已被 " + agentCount + " 个 Agent 引用，请先调整或删除关联 Agent"
            );
        }
        modelMapper.deleteById(id);
    }

    private void requireProviderExists(Long providerId) {
        if (providerMapper.findById(providerId) == null) {
            throw new BizException(ErrorCode.BAD_REQUEST, "所属模型厂商不存在: providerId=" + providerId);
        }
    }

    private LlmModelEntity requireModel(Long id) {
        LlmModelEntity entity = modelMapper.findById(id);
        if (entity == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "模型不存在: id=" + id);
        }
        return entity;
    }
}
