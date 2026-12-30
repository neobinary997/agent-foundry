package com.agentfoundry.agent;

import com.agentfoundry.mcp.McpServerBindings;
import org.springframework.stereotype.Component;

@Component
class AgentMcpServerBindings implements McpServerBindings {

    private final AgentMcpBindingMapper bindingMapper;

    AgentMcpServerBindings(AgentMcpBindingMapper bindingMapper) {
        this.bindingMapper = bindingMapper;
    }

    @Override
    public long count(long mcpServerId) {
        return bindingMapper.countByMcpServerId(mcpServerId);
    }

    @Override
    public void detachAll(long mcpServerId) {
        bindingMapper.deleteByMcpServerId(mcpServerId);
    }
}
