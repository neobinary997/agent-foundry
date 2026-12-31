package com.agentfoundry.config;

import org.springframework.boot.autoconfigure.condition.ConditionalOnResource;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.annotation.Order;
import org.springframework.http.CacheControl;

import java.time.Duration;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.web.servlet.config.annotation.ResourceHandlerRegistry;
import org.springframework.web.servlet.config.annotation.ViewControllerRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import static org.springframework.http.HttpMethod.GET;
import static org.springframework.http.HttpMethod.HEAD;

@Configuration(proxyBeanMethods = false)
@ConditionalOnResource(resources = "file:./public/index.html")
public class ConsoleWebConfig implements WebMvcConfigurer {
    private static final String PAGE = "/{page:login|change-password|providers|models|knowledge-bases|skills|mcp-servers|channels|agents|playground|runs|users|login-logs}";

    // 静态资源不续期登录会话，API 仍由控制台认证链逐项授权。
    @Bean
    @Order(1)
    SecurityFilterChain consolePages(HttpSecurity http) {
        return http.securityMatcher("/", "/index.html", PAGE, PAGE + "/", "/assets/**")
                .sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .authorizeHttpRequests(auth -> auth.requestMatchers(GET, "/**").permitAll()
                        .requestMatchers(HEAD, "/**").permitAll().anyRequest().denyAll())
                .build();
    }

    @Override
    public void addViewControllers(ViewControllerRegistry registry) {
        for (String path : new String[]{"/", PAGE, PAGE + "/"}) {
            registry.addViewController(path).setViewName("forward:/index.html");
        }
    }

    @Override
    public void addResourceHandlers(ResourceHandlerRegistry registry) {
        registry.addResourceHandler("/*.html").addResourceLocations("file:./public/").setCacheControl(CacheControl.noCache());
        // Vite emits content-hashed filenames into assets/ only.
        registry.addResourceHandler("/assets/**").addResourceLocations("file:./public/assets/")
                .setCacheControl(CacheControl.maxAge(Duration.ofDays(365)).cachePublic().immutable());
    }
}
