package com.agentfoundry.config;

import okhttp3.ConnectionPool;
import okhttp3.OkHttpClient;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import java.util.concurrent.TimeUnit;

@Configuration
public class OkHttpConfig {

    @Bean
    public OkHttpClient okHttpClient(AgentFoundryProperties properties) {
        AgentFoundryProperties.Http http = properties.getHttp();
        ConnectionPool pool = new ConnectionPool(
                http.getMaxIdleConnections(),
                http.getKeepAliveMinutes(),
                TimeUnit.MINUTES
        );
        return new OkHttpClient.Builder()
                .connectionPool(pool)
                .connectTimeout(http.getConnectTimeoutSeconds(), TimeUnit.SECONDS)
                .writeTimeout(30, TimeUnit.SECONDS)
                .readTimeout(120, TimeUnit.SECONDS)
                .retryOnConnectionFailure(false)
                .build();
    }
}
