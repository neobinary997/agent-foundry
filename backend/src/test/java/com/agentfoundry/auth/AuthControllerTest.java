package com.agentfoundry.auth;

import com.agentfoundry.common.api.RequestIdFilter;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.GlobalExceptionHandler;
import com.agentfoundry.persistence.entity.SysUserEntity;
import com.agentfoundry.persistence.mapper.SysUserMapper;
import jakarta.servlet.Filter;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.context.annotation.*;
import org.springframework.context.event.EventListener;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.mock.web.MockHttpSession;
import org.springframework.security.config.annotation.web.configuration.EnableWebSecurity;
import org.springframework.test.context.junit.jupiter.web.SpringJUnitWebConfig;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.context.WebApplicationContext;
import org.springframework.web.servlet.config.annotation.EnableWebMvc;
import tools.jackson.databind.ObjectMapper;

import java.time.*;
import java.util.ArrayList;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@SpringJUnitWebConfig(AuthControllerTest.Config.class)
class AuthControllerTest {
    private static final String LOGIN = """
            {"username":"sample","password":"sample input for tests"}
            """;
    private static final Instant START = Instant.parse("2026-01-01T00:00:00Z");

    @Configuration
    @EnableWebMvc
    @EnableWebSecurity
    @Import({AuthSecurityConfig.class, AuthController.class, AccountAuthentication.class, PasswordCodec.class,
            LoginEvents.class, GlobalExceptionHandler.class, ExampleApi.class})
    static class Config {
        @Bean @Primary Clock testClock() { return mock(Clock.class); }
        @Bean SysUserMapper users() { return mock(SysUserMapper.class); }
        @Bean ObjectMapper json() { return new ObjectMapper(); }
        @Bean LoginSessions sessions(Clock clock) {
            return new LoginSessions(clock, Duration.ofMinutes(10), Duration.ofMinutes(25));
        }
        final List<LoginEvent> events = new ArrayList<>();
        @EventListener void collect(LoginEvent event) { events.add(event); }
    }

    @RestController
    static class ExampleApi {
        @GetMapping({"/api/admin/channels", "/api/admin/channels/2/inbox", "/api/admin/models", "/api/health/ready"})
        String sample() { return "OK"; }
    }

    @Autowired WebApplicationContext context;
    @Autowired Config config;
    @Autowired Clock clock;
    @Autowired SysUserMapper users;
    @Autowired PasswordCodec passwords;
    @Autowired LoginSessions sessions;

    private MockMvc mvc;
    private SysUserEntity user;

    @BeforeEach
    void setup() {
        mvc = MockMvcBuilders.webAppContextSetup(context)
                .addFilters(new RequestIdFilter(), context.getBean("springSecurityFilterChain", Filter.class)).build();
        config.events.clear();
        when(clock.getZone()).thenReturn(ZoneOffset.UTC);
        minutes(0);
        user = new SysUserEntity();
        user.setId(7L);
        user.setUsername("sample");
        user.setDisplayName("示例");
        user.setRole("ADMIN");
        user.setEnabled(true);
        user.setFailedLoginCount(0);
        user.setMustChangePassword(false);
        user.setPasswordHash(passwords.encode("sample input for tests"));
        when(users.findByUsernameForUpdate("sample")).thenReturn(user);
        when(users.findByIdForUpdate(7L)).thenReturn(user);
        when(users.updateLoginState(any())).thenReturn(1);
        when(users.updatePassword(any())).thenReturn(1);
    }

    @Test
    void rotatesSessionAndCsrfAndOnlyLogsOutOneClient() throws Exception {
        mvc.perform(get("/api/health/ready")).andExpect(status().isOk());
        mvc.perform(get("/api/auth/me")).andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.code").value("UNAUTHENTICATED"));
        mvc.perform(post("/api/auth/login").contentType("application/json").content(LOGIN))
                .andExpect(status().isForbidden()).andExpect(jsonPath("$.code").value("CSRF_INVALID"));
        var first = new MockHttpSession();
        String oldToken = csrf(first);
        String oldId = first.getId();
        write(first, "/login", oldToken, LOGIN).andExpect(status().isOk())
                .andExpect(jsonPath("$.data.displayName").value("示例"))
                .andExpect(jsonPath("$.data.role").value("ADMIN"))
                .andExpect(jsonPath("$.data.passwordHash").doesNotExist());
        assertThat(first.getId()).isNotEqualTo(oldId);
        write(first, "/logout", oldToken, "").andExpect(status().isForbidden());
        write(first, "/login", csrf(first), LOGIN).andExpect(status().isConflict());
        var second = login();
        write(first, "/logout", csrf(first), "").andExpect(status().isOk());
        assertThat(first.isInvalid()).isTrue();
        mvc.perform(get("/api/auth/me").session(second)).andExpect(status().isOk())
                .andExpect(jsonPath("$.data.id").value(7));
        assertThat(config.events).extracting(LoginEvent::eventType).containsExactly("LOGIN", "LOGIN", "LOGOUT");
        assertThat(config.events.toString()).doesNotContain("sample input for tests", oldToken, user.getPasswordHash());
    }

    @Test
    void aSecondLoginThatEnteredAnonymouslyCannotReplaceAnAlreadyEstablishedSession() throws Exception {
        var session = login();
        var staleRequest = new MockHttpServletRequest();
        staleRequest.setSession(session);
        var controller = context.getBean(AuthController.class);
        try {
            assertThatThrownBy(() -> controller.login(new AuthController.LoginRequest("sample", "sample input for tests"),
                    null, staleRequest, new MockHttpServletResponse()))
                    .isInstanceOfSatisfying(BizException.class,
                            ex -> assertThat(ex.errorCode().name()).isEqualTo("ALREADY_AUTHENTICATED"));
        } finally {
            org.springframework.security.core.context.SecurityContextHolder.clearContext();
        }
        assertThat(config.events).hasSize(1);
    }

    @Test
    void publishesOneFailureEvenWhenTheLoginStateUpdateRollsBack() throws Exception {
        var client = new MockHttpSession();
        String token = csrf(client);
        when(users.updateLoginState(any())).thenReturn(0);
        TransactionSynchronizationManager.initSynchronization();
        try {
            write(client, "/login", token, LOGIN.replace("sample input", "wrong input"))
                    .andExpect(status().isInternalServerError());
            assertThat(config.events).isEmpty();
            TransactionSynchronizationManager.getSynchronizations().forEach(
                    sync -> sync.afterCompletion(TransactionSynchronization.STATUS_ROLLED_BACK));
            assertThat(config.events).extracting(LoginEvent::reasonCode).containsExactly("BAD_CREDENTIALS");
        } finally {
            TransactionSynchronizationManager.clearSynchronization();
        }
    }

    @Test
    void passwordChangeIsMandatoryAndRevokesEveryOldSession() throws Exception {
        user.setMustChangePassword(true);
        var first = login();
        var second = login();
        mvc.perform(get("/api/admin/models").session(first)).andExpect(status().isForbidden())
                .andExpect(jsonPath("$.code").value("PASSWORD_CHANGE_REQUIRED"));
        String token = csrf(first);
        String change = """
                {"currentPassword":"sample input for tests","newPassword":"replacement test input"}
                """;
        write(first, "/change-password", token, change.replace("sample", "wrong"))
                .andExpect(status().isBadRequest()).andExpect(jsonPath("$.code").value("CURRENT_PASSWORD_INVALID"));
        write(first, "/change-password", token, change).andExpect(status().isOk());
        assertThat(first.isInvalid()).isTrue();
        mvc.perform(get("/api/auth/me").session(second)).andExpect(status().isUnauthorized());
        var fresh = new MockHttpSession();
        write(fresh, "/login", csrf(fresh), LOGIN).andExpect(status().isUnauthorized());
        write(fresh, "/login", csrf(fresh), LOGIN.replace("sample input for tests", "replacement test input"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.mustChangePassword").value(false));
        mvc.perform(get("/api/admin/models").session(fresh)).andExpect(status().isOk());
    }

    @Test
    void pollsDoNotRefreshIdleTimeAndActivityCannotExtendAbsoluteLifetime() throws Exception {
        var polling = login();
        var active = login();
        minutes(8);
        mvc.perform(get("/api/admin/channels").session(polling)).andExpect(status().isOk());
        mvc.perform(get("/api/admin/channels/2/inbox").session(polling)).andExpect(status().isOk());
        mvc.perform(get("/api/admin/models").session(active)).andExpect(status().isOk());
        minutes(10);
        mvc.perform(get("/api/auth/me").session(polling)).andExpect(status().isUnauthorized());
        for (int minute : List.of(16, 24)) {
            minutes(minute);
            mvc.perform(get("/api/admin/models").session(active)).andExpect(status().isOk());
        }
        minutes(25);
        mvc.perform(get("/api/admin/models").session(active)).andExpect(status().isUnauthorized());
    }

    @Test
    void deniedWritesDoNotKeepSessionsAlive() throws Exception {
        var client = login();
        minutes(9);
        mvc.perform(post("/api/auth/logout").session(client)).andExpect(status().isForbidden());
        minutes(10);
        mvc.perform(post("/api/auth/logout").session(client)).andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.code").value("UNAUTHENTICATED"));
    }

    @Test
    void revocationIsScopedAndRejectsLoginsStartedBeforeTheChange() throws Exception {
        var client = login();
        long before = sessions.revision();
        sessions.revokeAll(8L);
        mvc.perform(get("/api/auth/me").session(client)).andExpect(status().isOk());
        sessions.revokeAll(7L);
        mvc.perform(get("/api/auth/me").session(client)).andExpect(status().isUnauthorized());
        var identity = new CurrentUser(7L, "sample", "示例", "ADMIN", false);
        assertThatThrownBy(() -> sessions.signIn(identity, before,
                new MockHttpServletRequest(), new MockHttpServletResponse())).isInstanceOf(BizException.class);
        mvc.perform(get("/api/auth/me").session(login())).andExpect(status().isOk());
    }

    @Test
    void fifthFailureAndLaterAttemptsReturnRetryAfterAndPublishOnlyOneEventEach() throws Exception {
        var client = new MockHttpSession();
        String token = csrf(client);
        for (int i = 0; i < 4; i++) {
            write(client, "/login", token, LOGIN.replace("sample", "unknown"))
                    .andExpect(status().isUnauthorized()).andExpect(jsonPath("$.code").value("INVALID_CREDENTIALS"));
        }
        write(client, "/login", token, LOGIN.replace("sample", "unknown"))
                .andExpect(status().isTooManyRequests()).andExpect(header().string("Retry-After", "900"))
                .andExpect(jsonPath("$.code").value("LOGIN_RATE_LIMITED"));
        minutes(1);
        write(client, "/login", token, LOGIN.replace("sample", "unknown"))
                .andExpect(status().isTooManyRequests()).andExpect(header().string("Retry-After", "840"));
        assertThat(config.events).extracting(LoginEvent::reasonCode).containsExactly(
                "UNKNOWN_USER", "UNKNOWN_USER", "UNKNOWN_USER", "UNKNOWN_USER", "LIMIT_REACHED", "RATE_LIMITED");
        assertThat(config.events).allMatch(event -> event.userId() == null && event.sourceIp().equals("127.0.0.1"));
    }

    private void minutes(long minutes) {
        when(clock.instant()).thenReturn(START.plus(Duration.ofMinutes(minutes)));
    }

    private MockHttpSession login() throws Exception {
        var session = new MockHttpSession();
        write(session, "/login", csrf(session), LOGIN).andExpect(status().isOk());
        return session;
    }

    private String csrf(MockHttpSession session) throws Exception {
        var response = mvc.perform(get("/api/auth/csrf").session(session)).andExpect(status().isOk())
                .andExpect(jsonPath("$.data.headerName").value("X-CSRF-TOKEN"))
                .andReturn().getResponse();
        return config.json().readTree(response.getContentAsByteArray()).at("/data/token").asString();
    }

    private ResultActions write(MockHttpSession session, String path, String token, String body) throws Exception {
        return mvc.perform(post("/api/auth" + path).session(session).header("X-CSRF-TOKEN", token)
                        .header("X-Request-Id", "sample-id").header("X-Forwarded-For", "192.0.2.1")
                        .contentType("application/json").content(body))
                .andExpect(header().string("X-Request-Id", "sample-id"))
                .andExpect(jsonPath("$.requestId").value("sample-id"))
                .andExpect(header().string("Cache-Control", org.hamcrest.Matchers.containsString("no-store")));
    }
}
