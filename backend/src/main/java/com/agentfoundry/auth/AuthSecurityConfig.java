package com.agentfoundry.auth;

import com.agentfoundry.common.api.ApiResponse;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.csrf.CsrfException;
import org.springframework.security.web.csrf.CsrfFilter;
import org.springframework.web.filter.OncePerRequestFilter;
import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.time.Clock;

@Configuration
public class AuthSecurityConfig {

    @Bean
    Clock authClock() {
        return Clock.systemUTC();
    }

    @Bean
    SecurityFilterChain consoleSecurity(HttpSecurity http, LoginSessions sessions, ObjectMapper json) {
        http.securityContext(context -> context.securityContextRepository(sessions.contexts))
                .requestCache(AbstractHttpConfigurer::disable)
                .logout(AbstractHttpConfigurer::disable)
                .addFilterBefore(new OncePerRequestFilter() {
                    @Override
                    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response,
                                                    FilterChain chain) throws ServletException, IOException {
                        sessions.validate(request);
                        chain.doFilter(request, response);
                        if (response.getStatus() < 400) sessions.recordActivity(request);
                    }
                }, CsrfFilter.class)
                .csrf(config -> config.csrfTokenRepository(sessions.csrf))
                .exceptionHandling(errors -> errors
                        .authenticationEntryPoint((request, response, error) ->
                                reject(json, response, 401, "UNAUTHENTICATED", "请重新登录"))
                        .accessDeniedHandler((request, response, error) -> {
                            var auth = SecurityContextHolder.getContext().getAuthentication();
                            if (error instanceof CsrfException) {
                                if (auth == null && !request.getRequestURI().equals(request.getContextPath() + "/api/auth/login")) {
                                    reject(json, response, 401, "UNAUTHENTICATED", "请重新登录");
                                } else {
                                    reject(json, response, 403, "CSRF_INVALID", "页面验证已失效，请重新操作");
                                }
                            } else if (auth != null && auth.getPrincipal() instanceof CurrentUser user && user.mustChangePassword()) {
                                reject(json, response, 403, "PASSWORD_CHANGE_REQUIRED", "请先修改密码");
                            } else {
                                reject(json, response, 403, "FORBIDDEN", "无权执行此操作");
                            }
                        }))
                .authorizeHttpRequests(auth -> auth
                        .requestMatchers(HttpMethod.GET, "/api/health/ready", "/api/auth/csrf").permitAll()
                        .requestMatchers(HttpMethod.POST, "/api/auth/login").permitAll()
                        .requestMatchers(HttpMethod.GET, "/api/auth/me").authenticated()
                        .requestMatchers(HttpMethod.POST, "/api/auth/logout", "/api/auth/change-password").authenticated()
                        .requestMatchers("/api/admin/**", "/api/playground/**").hasAnyRole("ADMIN", "SUPER_ADMIN")
                        .anyRequest().denyAll());
        return http.build();
    }

    private static void reject(ObjectMapper json, HttpServletResponse response, int status, String code, String message)
            throws IOException {
        response.setStatus(status);
        response.setContentType(MediaType.APPLICATION_JSON_VALUE);
        json.writeValue(response.getOutputStream(), ApiResponse.error(code, message));
    }
}
