package com.agentfoundry.channel;

public record ChannelCredentials(String appId, String appSecret) {
    @Override
    public String toString() {
        return "ChannelCredentials[redacted]";
    }
}
