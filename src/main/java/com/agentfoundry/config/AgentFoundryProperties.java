package com.agentfoundry.config;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

@Component
@ConfigurationProperties(prefix = "agentfoundry")
public class AgentFoundryProperties {

    private final Crypto crypto = new Crypto();
    private final Http http = new Http();

    public Crypto getCrypto() {
        return crypto;
    }

    public Http getHttp() {
        return http;
    }

    public static class Crypto {
        private String masterKey = "";

        public String getMasterKey() {
            return masterKey;
        }

        public void setMasterKey(String masterKey) {
            this.masterKey = masterKey;
        }
    }

    public static class Http {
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
}
