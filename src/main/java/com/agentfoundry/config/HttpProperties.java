package com.agentfoundry.config;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

@Component
@ConfigurationProperties(prefix = "http")
public class HttpProperties {

    private int connectTimeoutSeconds = 15;
    private int maxIdleConnections = 32;
    private int keepAliveMinutes = 5;

    public int getConnectTimeoutSeconds() {
        return connectTimeoutSeconds;
    }

    public void setConnectTimeoutSeconds(int connectTimeoutSeconds) {
        this.connectTimeoutSeconds = connectTimeoutSeconds;
    }

    public int getMaxIdleConnections() {
        return maxIdleConnections;
    }

    public void setMaxIdleConnections(int maxIdleConnections) {
        this.maxIdleConnections = maxIdleConnections;
    }

    public int getKeepAliveMinutes() {
        return keepAliveMinutes;
    }

    public void setKeepAliveMinutes(int keepAliveMinutes) {
        this.keepAliveMinutes = keepAliveMinutes;
    }
}
