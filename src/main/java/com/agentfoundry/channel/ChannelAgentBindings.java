package com.agentfoundry.channel;

import com.agentfoundry.agent.AgentBindings;
import org.springframework.stereotype.Component;

@Component
class ChannelAgentBindings implements AgentBindings {

    private final ChannelMapper channels;

    ChannelAgentBindings(ChannelMapper channels) {
        this.channels = channels;
    }

    @Override
    public long count(long agentId) {
        return channels.countByAgentId(agentId);
    }

    @Override
    public void detachAll(long agentId) {
        channels.unbindAgent(agentId);
    }
}
