package com.agentfoundry.channel;

public interface ChannelAdapter {
    String type();
    ChannelConnection open(ChannelCredentials credentials);
}
