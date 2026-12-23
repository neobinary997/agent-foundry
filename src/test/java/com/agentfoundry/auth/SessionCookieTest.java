package com.agentfoundry.auth;

import com.agentfoundry.common.api.RequestIdFilter;
import com.agentfoundry.config.WebCorsConfig;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.config.YamlPropertiesFactoryBean;
import org.springframework.boot.autoconfigure.EnableAutoConfiguration;
import org.springframework.boot.jdbc.autoconfigure.DataSourceAutoConfiguration;
import org.springframework.boot.security.autoconfigure.UserDetailsServiceAutoConfiguration;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Import;
import org.springframework.core.io.ClassPathResource;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;

@SpringBootTest(classes = SessionCookieTest.Config.class, webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {"spring.config.name=cookie-test", "server.address=127.0.0.1",
                "server.servlet.session.cookie.secure=true", "agentfoundry.auth.idle-timeout=2h",
                "agentfoundry.auth.max-lifetime=24h"})
class SessionCookieTest {
    @Configuration
    @EnableAutoConfiguration(exclude = {DataSourceAutoConfiguration.class, UserDetailsServiceAutoConfiguration.class})
    @Import({AuthSecurityConfig.class, WebCorsConfig.class, RequestIdFilter.class, AuthController.class,
            LoginSessions.class, LoginEvents.class})
    static class Config {
        @Bean AccountAuthentication accounts() { return mock(AccountAuthentication.class); }
    }

    @DynamicPropertySource
    static void serverSettings(DynamicPropertyRegistry registry) {
        // 只取项目的服务端配置，不解析本机配置导入或连接数据源。
        var yaml = new YamlPropertiesFactoryBean();
        yaml.setResources(new ClassPathResource("application.yml"));
        yaml.getObject().forEach((key, value) -> {
            if (key.toString().startsWith("server.servlet.session.")) {
                registry.add(key.toString(), () -> value);
            }
        });
    }

    @Test
    void emitsSecureCookieWhenTlsTerminatesAtTheProxy(@LocalServerPort int port) throws Exception {
        String host = "127.0.0.1:" + port;
        var request = HttpRequest.newBuilder(URI.create("http://" + host + "/api/auth/csrf"))
                .header("Origin", "https://" + host).header("X-Forwarded-Proto", "http").build();
        try (var client = HttpClient.newHttpClient()) {
            var response = client.send(request, HttpResponse.BodyHandlers.discarding());
            assertThat(response.statusCode()).isEqualTo(200);
            var cookie = response.headers().firstValue("Set-Cookie").orElseThrow();
            assertThat(cookie.substring(cookie.indexOf(';'))).contains("HttpOnly", "SameSite=Lax", "Secure");
        }
    }
}
