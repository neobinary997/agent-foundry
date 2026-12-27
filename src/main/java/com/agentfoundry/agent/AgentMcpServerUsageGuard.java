package com.agentfoundry.agent;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.mcp.McpServerUsageGuard;
import org.springframework.stereotype.Component;

@Component
class AgentMcpServerUsageGuard implements McpServerUsageGuard {

    private final AgentMcpBindingMapper bindingMapper;

    AgentMcpServerUsageGuard(AgentMcpBindingMapper bindingMapper) {
        this.bindingMapper = bindingMapper;
    }

    @Override
    public void ensureCanDelete(long mcpServerId) {
        long bindingCount = bindingMapper.countByMcpServerId(mcpServerId);
        if (bindingCount > 0) {
            throw new BizException(
                    ErrorCode.CONFLICT,
                    "该 MCP 服务仍被 " + bindingCount + " 个 Agent 绑定，请先解除绑定后再删除"
            );
        }
    }
}
