package com.agentfoundry.auth;

import com.agentfoundry.common.api.ApiResponse;
import com.agentfoundry.config.WebCorsConfig;
import jakarta.servlet.DispatcherType;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.MediaType;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configurers.AbstractHttpConfigurer;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.csrf.*;
import org.springframework.security.web.util.matcher.RequestMatcher;
import org.springframework.web.context.request.async.WebAsyncUtils;
import org.springframework.web.filter.OncePerRequestFilter;
import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.time.Clock;
import java.util.function.Supplier;

import static org.springframework.http.HttpMethod.*;
import static org.springframework.security.web.servlet.util.matcher.PathPatternRequestMatcher.pathPattern;

@Configuration
public class AuthSecurityConfig {
    private static final RequestMatcher LOGIN = pathPattern(POST, "/api/auth/login");
    private static final RequestMatcher STREAM = pathPattern(POST, "/api/playground/chat/stream");
    private static final String CONFIG = "/api/admin/{resource:providers|models|agents|channels|mcp-servers|skills|knowledge-bases}";
    private static final String KNOWLEDGE = "/api/admin/knowledge-bases/{id:[0-9]+}";
    private static final String DOCUMENTS = KNOWLEDGE + "/documents";
    private static final String DOCUMENT = DOCUMENTS + "/{documentId:[0-9]+}";
    private static final String ITEM = CONFIG + "/{id:[0-9]+}";

    @Bean
    Clock authClock() {
        return Clock.systemUTC();
    }

    @Bean
    SecurityFilterChain consoleSecurity(HttpSecurity http, LoginSessions sessions, ObjectMapper json, WebCorsConfig cors) {
        http.securityContext(context -> context.securityContextRepository(sessions.contexts))
                .requestCache(AbstractHttpConfigurer::disable)
                .logout(AbstractHttpConfigurer::disable)
                .addFilterBefore(new OncePerRequestFilter() {
                    @Override
                    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response,
                                                    FilterChain chain) throws ServletException, IOException {
                        if (!cors.allows(request)) {
                            reject(json, response, 403, "FORBIDDEN", "不允许跨域访问");
                            return;
                        }
                        sessions.validate(request);
                        chain.doFilter(request, response);
                        if (response.getStatus() < 400) sessions.recordActivity(request);
                    }
                }, CsrfFilter.class)
                .csrf(config -> config.csrfTokenRepository(sessions.csrf).csrfTokenRequestHandler(new HeaderCsrfHandler()))
                .exceptionHandling(errors -> errors
                        .authenticationEntryPoint((request, response, error) ->
                                reject(json, response, 401, "UNAUTHENTICATED", "请重新登录"))
                        .accessDeniedHandler((request, response, error) -> {
                            var auth = SecurityContextHolder.getContext().getAuthentication();
                            if (error instanceof CsrfException) {
                                if (auth == null && !LOGIN.matches(request)) {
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
                        // 仅放行已建流的 MVC 结果派发，避免退出后向已提交的流写入认证错误。
                        .requestMatchers(request -> request.getDispatcherType() == DispatcherType.ASYNC
                                && STREAM.matches(request) && WebAsyncUtils.getAsyncManager(request).hasConcurrentResult()).permitAll()
                        .requestMatchers(GET, "/api/health/ready", "/api/auth/csrf").permitAll()
                        .requestMatchers(LOGIN).permitAll()
                        .requestMatchers(GET, "/api/auth/me").authenticated()
                        .requestMatchers(POST, "/api/auth/logout", "/api/auth/change-password").authenticated()
                        .requestMatchers(
                                pathPattern(GET, "/api/admin/login-logs"),
                                pathPattern(GET, "/api/admin/users"), pathPattern(POST, "/api/admin/users"),
                                pathPattern(PUT, "/api/admin/users/{id}"),
                                pathPattern(PATCH, "/api/admin/users/{id}/enabled"),
                                pathPattern(POST, "/api/admin/users/{id}/reset-password")).hasRole("SUPER_ADMIN")
                        .requestMatchers(
                                pathPattern(GET, CONFIG), pathPattern(POST, CONFIG),
                                pathPattern(GET, ITEM), pathPattern(PUT, ITEM), pathPattern(DELETE, ITEM),
                                pathPattern(PATCH, ITEM + "/enabled"),
                                pathPattern(POST, "/api/admin/skills/import"),
                                pathPattern(GET, "/api/admin/skills/{id}/export"),
                                pathPattern(POST, KNOWLEDGE + "/preview"),
                                pathPattern(POST, KNOWLEDGE + "/search"), pathPattern(POST, KNOWLEDGE + "/rebuild"),
                                pathPattern(GET, DOCUMENTS), pathPattern(POST, DOCUMENTS),
                                pathPattern(DELETE, DOCUMENT), pathPattern(GET, DOCUMENT + "/chunks"),
                                pathPattern(POST, DOCUMENT + "/retry"),
                                pathPattern(POST, "/api/admin/providers/{id}/test"),
                                pathPattern(GET, "/api/admin/{resource:agents|mcp-servers|skills}/{id}/binding-count"),
                                pathPattern(POST, "/api/admin/mcp-servers/{id}/sync"),
                                pathPattern(POST, "/api/admin/operations/{id}/cancel"),
                                pathPattern(PUT, "/api/admin/agents/{id}/mcp-bindings"),
                                pathPattern(POST, "/api/admin/channels/{id}/restart"),
                                pathPattern(GET, "/api/admin/channels/{id}/inbox"),
                                pathPattern(POST, "/api/admin/channels/{id}/inbox/{action:replay|ignore}"),
                                pathPattern(GET, "/api/admin/runs"), pathPattern(GET, "/api/admin/runs/{id}"),
                                pathPattern(GET, "/api/playground/sessions"), pathPattern(POST, "/api/playground/sessions"),
                                pathPattern(GET, "/api/playground/sessions/{key}/messages"),
                                pathPattern(DELETE, "/api/playground/sessions/{key}/messages"),
                                pathPattern(DELETE, "/api/playground/sessions/{key}"),
                                pathPattern(POST, "/api/playground/runs/{id}/cancel"), STREAM)
                        .hasAnyRole("ADMIN", "SUPER_ADMIN")
                        .anyRequest().denyAll());
        return http.build();
    }

    private static final class HeaderCsrfHandler implements CsrfTokenRequestHandler {
        private final XorCsrfTokenRequestAttributeHandler delegate = new XorCsrfTokenRequestAttributeHandler();

        @Override
        public void handle(HttpServletRequest request, HttpServletResponse response, Supplier<CsrfToken> token) {
            delegate.handle(request, response, token);
        }

        @Override
        public String resolveCsrfTokenValue(HttpServletRequest request, CsrfToken token) {
            return request.getHeader(token.getHeaderName()) == null ? null : delegate.resolveCsrfTokenValue(request, token);
        }
    }

    private static void reject(ObjectMapper json, HttpServletResponse response, int status, String code, String message)
            throws IOException {
        response.setStatus(status);
        response.setContentType(MediaType.APPLICATION_JSON_VALUE);
        json.writeValue(response.getOutputStream(), ApiResponse.error(code, message));
    }
}
