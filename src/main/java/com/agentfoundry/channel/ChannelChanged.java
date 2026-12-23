package com.agentfoundry.channel;

public record ChannelChanged(long channelId, boolean restart) {
}
