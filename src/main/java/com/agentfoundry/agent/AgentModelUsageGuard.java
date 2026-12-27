package com.agentfoundry.agent;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.llm.ModelUsageGuard;
import org.springframework.stereotype.Component;

@Component
class AgentModelUsageGuard implements ModelUsageGuard {

    private final AgentMapper agentMapper;

    AgentModelUsageGuard(AgentMapper agentMapper) {
        this.agentMapper = agentMapper;
    }

    @Override
    public void ensureCanDelete(long modelId) {
        long agentCount = agentMapper.countByModelId(modelId);
        if (agentCount > 0) {
            throw new BizException(
                    ErrorCode.CONFLICT,
                    "该模型已被 " + agentCount + " 个 Agent 引用，请先调整或删除关联 Agent"
            );
        }
    }

    @Override
    public void ensureCanChangeType(long modelId) {
        if (agentMapper.countByModelId(modelId) > 0) {
            throw new BizException(ErrorCode.CONFLICT, "该模型已被 Agent 引用，无法切换类型");
        }
    }
}
