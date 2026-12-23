package com.agentfoundry.auth;

import com.agentfoundry.common.api.RequestIdFilter;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.GlobalExceptionHandler;
import com.agentfoundry.config.WebCorsConfig;
import com.agentfoundry.persistence.entity.SysUserEntity;
import com.agentfoundry.persistence.mapper.SysUserMapper;
import com.agentfoundry.playground.PlaygroundCancelResponse;
import com.agentfoundry.playground.PlaygroundController;
import com.agentfoundry.playground.PlaygroundService;
import jakarta.servlet.Filter;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.context.annotation.*;
import org.springframework.context.event.EventListener;
import org.springframework.http.HttpMethod;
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
import org.springframework.web.bind.annotation.*;
import org.springframework.web.context.WebApplicationContext;
import org.springframework.web.servlet.config.annotation.EnableWebMvc;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;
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
            LoginEvents.class, GlobalExceptionHandler.class, ExampleApi.class, WebCorsConfig.class, PlaygroundController.class})
    static class Config {
        @Bean @Primary Clock testClock() { return mock(Clock.class); }
        @Bean SysUserMapper users() { return mock(SysUserMapper.class); }
        @Bean PlaygroundService playground() { return mock(PlaygroundService.class); }
        @Bean ObjectMapper json() { return new ObjectMapper(); }
        @Bean LoginSessions sessions(Clock clock) {
            return new LoginSessions(clock, Duration.ofMinutes(10), Duration.ofMinutes(25));
        }
        final List<LoginEvent> events = new ArrayList<>();
        @EventListener void collect(LoginEvent event) { events.add(event); }
    }

    @RestController
    static class ExampleApi {
        @GetMapping({"/api/admin/channels", "/api/admin/channels/2/inbox", "/api/admin/models", "/api/health/ready",
                "/api/admin/users", "/api/admin/login-logs", "/api/admin/unknown", "/api/playground/unknown"})
        String sample() { return "OK"; }

        @PostMapping({"/api/admin/users/2/reset-password", "/api/admin/login-logs"})
        String write() { return "OK"; }

        @RequestMapping(path = {"/api/admin/models/2", "/api/admin/models/2/enabled"},
                method = {RequestMethod.PUT, RequestMethod.PATCH, RequestMethod.DELETE})
        String modify() { return "OK"; }
    }

    @Autowired WebApplicationContext context;
    @Autowired Config config;
    @Autowired Clock clock;
    @Autowired SysUserMapper users;
    @Autowired PasswordCodec passwords;
    @Autowired LoginSessions sessions;
    @Autowired PlaygroundService playground;

    private MockMvc mvc;
    private SysUserEntity user;

    @BeforeEach
    void setup() {
        mvc = MockMvcBuilders.webAppContextSetup(context)
                .addFilters(new RequestIdFilter(), context.getBean("springSecurityFilterChain", Filter.class)).build();
        config.events.clear();
        reset(playground);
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
        when(users.findById(7L)).thenReturn(user);
        when(users.findByIdForUpdate(7L)).thenReturn(user);
        when(users.updateLoginState(any())).thenReturn(1);
        when(users.updatePassword(any())).thenReturn(1);
    }

    @Test
    void onlySuperAdminCanManageUsersAndReadLogsAndUndeclaredRoutesStayClosed() throws Exception {
        var admin = login();
        user.setRole("SUPER_ADMIN");
        var root = login();
        for (String path : List.of("/api/admin/users", "/api/admin/login-logs")) {
            mvc.perform(get(path).session(admin)).andExpect(status().isForbidden())
                    .andExpect(jsonPath("$.code").value("FORBIDDEN"));
            mvc.perform(get(path).session(root)).andExpect(status().isOk());
        }
        for (String path : List.of("/api/admin/unknown", "/api/playground/unknown", "/api/health/other")) {
            mvc.perform(get(path).session(root)).andExpect(status().isForbidden());
        }
        String reset = "/api/admin/users/2/reset-password";
        mvc.perform(post(reset).session(admin)).andExpect(status().isForbidden())
                .andExpect(jsonPath("$.code").value("CSRF_INVALID"));
        mvc.perform(post(reset).session(admin).header("X-CSRF-TOKEN", csrf(admin)))
                .andExpect(status().isForbidden()).andExpect(jsonPath("$.code").value("FORBIDDEN"));
        mvc.perform(post(reset).session(root).header("X-CSRF-TOKEN", csrf(root))).andExpect(status().isOk());
        mvc.perform(post("/api/admin/login-logs").session(root).header("X-CSRF-TOKEN", csrf(root)))
                .andExpect(status().isForbidden());
    }

    @Test
    void businessWritesRequireHeaderAndAllowBothRoles() throws Exception {
        when(playground.cancelRun(any(CurrentUser.class), eq(7L))).thenReturn(new PlaygroundCancelResponse(true));
        for (String role : List.of("ADMIN", "SUPER_ADMIN")) {
            user.setRole(role);
            var client = login();
            String token = csrf(client);
            for (HttpMethod method : List.of(HttpMethod.PUT, HttpMethod.PATCH, HttpMethod.DELETE)) {
                String path = "/api/admin/models/2" + (method == HttpMethod.PATCH ? "/enabled" : "");
                mvc.perform(request(method, path).session(client)).andExpect(status().isForbidden())
                        .andExpect(jsonPath("$.code").value("CSRF_INVALID"));
                mvc.perform(request(method, path).session(client).header("X-CSRF-TOKEN", token))
                        .andExpect(status().isOk());
            }
            mvc.perform(post("/api/playground/runs/7/cancel").session(client).header("X-CSRF-TOKEN", token))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.data.cancelled").value(true));
        }
        verify(playground, times(2)).cancelRun(argThat(current -> current.id() == 7), eq(7L));
    }

    @Test
    void rejectsInvalidStreamAndCancelBeforeCallingPlayground() throws Exception {
        var admin = login();
        user.setMustChangePassword(true);
        var forced = login();
        for (String path : List.of("/api/playground/chat/stream", "/api/playground/runs/7/cancel")) {
            mvc.perform(post(path).accept("text/event-stream").header("X-Request-Id", "stream-test"))
                    .andExpect(status().isUnauthorized()).andExpect(request().asyncNotStarted())
                    .andExpect(content().contentTypeCompatibleWith("application/json"))
                    .andExpect(jsonPath("$.code").value("UNAUTHENTICATED"))
                    .andExpect(jsonPath("$.requestId").value("stream-test"));
            mvc.perform(post(path).session(admin).param("_csrf", csrf(admin)).contentType("application/json")
                            .content("{\"agentId\":3,\"message\":\"sample\"}"))
                    .andExpect(status().isForbidden()).andExpect(request().asyncNotStarted())
                    .andExpect(jsonPath("$.code").value("CSRF_INVALID"));
            mvc.perform(post(path).session(forced).header("X-CSRF-TOKEN", csrf(forced)))
                    .andExpect(status().isForbidden()).andExpect(request().asyncNotStarted())
                    .andExpect(jsonPath("$.code").value("PASSWORD_CHANGE_REQUIRED"));
        }
        verifyNoInteractions(playground);
    }

    @Test
    void authorizedStreamCompletesAfterLogoutWithoutDispatchingAnotherRun() throws Exception {
        var admin = login();
        var emitter = new SseEmitter();
        when(playground.streamChat(any(CurrentUser.class), any())).thenReturn(emitter);
        String token = csrf(admin);
        var result = mvc.perform(post("/api/playground/chat/stream").session(admin).header("X-CSRF-TOKEN", token)
                        .contentType("application/json").accept("text/event-stream")
                        .content("{\"agentId\":3,\"message\":\"sample\"}"))
                .andExpect(request().asyncStarted()).andReturn();
        emitter.send("sample");
        write(admin, "/logout", token, "").andExpect(status().isOk());
        emitter.complete();
        mvc.perform(asyncDispatch(result)).andExpect(status().isOk())
                .andExpect(content().contentTypeCompatibleWith("text/event-stream"))
                .andExpect(content().string(org.hamcrest.Matchers.containsString("data:sample")));
        verify(playground).streamChat(argThat(current -> current.id() == 7), any());
        verifyNoMoreInteractions(playground);
    }

    @Test
    void crossOriginRequestsCannotReadTokensOrUseForwardedHeadersToChangeOrigin() throws Exception {
        mvc.perform(get("/api/auth/csrf").header("Host", "console.test").header("Origin", "http://localhost:5173")
                        .header("X-Forwarded-Host", "localhost:5173"))
                .andExpect(status().isForbidden()).andExpect(header().doesNotExist("Access-Control-Allow-Origin"))
                .andExpect(jsonPath("$.code").value("FORBIDDEN"));
        mvc.perform(get("/api/auth/csrf").secure(true).header("Host", "console.test")
                        .header("Origin", "https://console.test"))
                .andExpect(status().isOk()).andExpect(header().doesNotExist("Access-Control-Allow-Origin"));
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
