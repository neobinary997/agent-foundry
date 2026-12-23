package com.agentfoundry.auth;

import com.agentfoundry.common.api.ApiResponse;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.web.csrf.CsrfToken;
import org.springframework.web.bind.annotation.*;

import java.time.Clock;

@RestController
@RequestMapping("/api/auth")
public class AuthController {

    private final AccountAuthentication accounts;
    private final LoginSessions sessions;
    private final ApplicationEventPublisher events;
    private final Clock clock;

    public AuthController(AccountAuthentication accounts, LoginSessions sessions,
                          ApplicationEventPublisher events, Clock clock) {
        this.accounts = accounts;
        this.sessions = sessions;
        this.events = events;
        this.clock = clock;
    }

    @GetMapping("/csrf")
    public ApiResponse<CsrfInfo> csrf(CsrfToken token) {
        return ApiResponse.ok(new CsrfInfo(token.getHeaderName(), token.getToken()));
    }

    @PostMapping("/login")
    public ResponseEntity<ApiResponse<?>> login(@RequestBody LoginRequest body,
                                                @AuthenticationPrincipal CurrentUser current,
                                                HttpServletRequest request, HttpServletResponse response) {
        if (current != null) throw new BizException(ErrorCode.ALREADY_AUTHENTICATED, "请先退出当前账号");
        long version = sessions.revision();
        LoginAttempt attempt = accounts.login(body.username(), body.password());
        boolean limited = attempt.retryAfterSeconds() > 0;
        if (attempt.user() != null) sessions.signIn(attempt.user(), version, request, response);
        String result = limited ? "LOCKED" : attempt.user() == null ? "FAILURE" : "SUCCESS";
        events.publishEvent(new LoginEvent(attempt.userId(), attempt.username(), request.getRemoteAddr(),
                "LOGIN", result, attempt.reasonCode(), clock.instant()));
        if (limited) {
            return ResponseEntity.status(429).header(HttpHeaders.RETRY_AFTER, Long.toString(attempt.retryAfterSeconds()))
                    .body(ApiResponse.error("LOGIN_RATE_LIMITED", "登录尝试过多，请稍后重试"));
        }
        if (attempt.user() == null) {
            return ResponseEntity.status(401).body(ApiResponse.error("INVALID_CREDENTIALS", "账号或密码错误"));
        }
        return ResponseEntity.ok(ApiResponse.ok(attempt.user()));
    }

    @GetMapping("/me")
    public ApiResponse<CurrentUser> me(@AuthenticationPrincipal CurrentUser user) {
        return ApiResponse.ok(user);
    }

    @PostMapping("/logout")
    public ApiResponse<Void> logout(@AuthenticationPrincipal CurrentUser user, HttpServletRequest request) {
        sessions.signOut(request);
        events.publishEvent(new LoginEvent(user.id(), user.username(), request.getRemoteAddr(),
                "LOGOUT", "SUCCESS", null, clock.instant()));
        return ApiResponse.ok();
    }

    @PostMapping("/change-password")
    public ApiResponse<Void> changePassword(@AuthenticationPrincipal CurrentUser user,
                                            @RequestBody PasswordChange body, HttpServletRequest request) {
        accounts.changePassword(user.id(), body.currentPassword(), body.newPassword());
        sessions.revokeAll(user.id());
        sessions.signOut(request);
        return ApiResponse.ok();
    }

    public record CsrfInfo(String headerName, String token) {
        @Override public String toString() { return "CsrfInfo[redacted]"; }
    }

    public record LoginRequest(String username, String password) {
        @Override public String toString() { return "LoginRequest[redacted]"; }
    }

    public record PasswordChange(String currentPassword, String newPassword) {
        @Override public String toString() { return "PasswordChange[redacted]"; }
    }
}
