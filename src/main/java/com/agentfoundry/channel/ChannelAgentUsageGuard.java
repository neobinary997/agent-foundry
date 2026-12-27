package com.agentfoundry.channel;

import com.agentfoundry.agent.AgentUsageGuard;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import org.springframework.stereotype.Component;

@Component
class ChannelAgentUsageGuard implements AgentUsageGuard {

    private final ChannelMapper channels;

    ChannelAgentUsageGuard(ChannelMapper channels) {
        this.channels = channels;
    }

    @Override
    public void ensureCanDelete(long agentId) {
        if (channels.countByAgentId(agentId) > 0) {
            throw new BizException(ErrorCode.CONFLICT, "请先解除渠道与该 Agent 的绑定");
        }
    }
}
