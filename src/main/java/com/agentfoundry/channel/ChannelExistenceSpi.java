package com.agentfoundry.channel;

import com.agentfoundry.session.ChannelExistenceLookup;
import org.springframework.stereotype.Component;

import java.util.List;

@Component
class ChannelExistenceSpi implements ChannelExistenceLookup {

    private final ChannelMapper channels;

    ChannelExistenceSpi(ChannelMapper channels) {
        this.channels = channels;
    }

    @Override
    public List<Long> findExistingChannelIds() {
        return channels.findAll(null, null).stream().map(ChannelEntity::getId).toList();
    }
}
