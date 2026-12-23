package com.agentfoundry.config;

import jakarta.servlet.http.HttpServletRequest;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpHeaders;
import org.springframework.stereotype.Component;

@Component
public class WebCorsConfig {
    private final boolean secureCookie;

    public WebCorsConfig(@Value("${server.servlet.session.cookie.secure:false}") boolean secureCookie) {
        this.secureCookie = secureCookie;
    }

    public boolean allows(HttpServletRequest request) {
        String origin = request.getHeader(HttpHeaders.ORIGIN);
        if (origin == null) return true;
        // 同源代理保留浏览器的 Host。TLS 在入口终止时由部署配置指定，忽略客户端转发头。
        String scheme = request.isSecure() || secureCookie ? "https://" : "http://";
        String host = request.getHeader(HttpHeaders.HOST);
        return host != null && origin.equalsIgnoreCase(scheme + host);
    }
}
