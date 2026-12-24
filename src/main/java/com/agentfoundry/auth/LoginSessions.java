package com.agentfoundry.auth;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.web.context.HttpSessionSecurityContextRepository;
import org.springframework.security.web.csrf.HttpSessionCsrfTokenRepository;
import org.springframework.stereotype.Service;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;

@Service
public class LoginSessions {

    private final Clock clock;
    private final Duration idleTimeout;
    private final Duration maxLifetime;
    private final AtomicLong revision = new AtomicLong();
    private final ConcurrentHashMap<Long, Long> revokedAt = new ConcurrentHashMap<>();
    final HttpSessionSecurityContextRepository contexts = new HttpSessionSecurityContextRepository();
    final HttpSessionCsrfTokenRepository csrf = new HttpSessionCsrfTokenRepository();

    public LoginSessions(Clock clock,
                         @Value("${auth.idle-timeout}") Duration idleTimeout,
                         @Value("${auth.max-lifetime}") Duration maxLifetime) {
        if (idleTimeout.compareTo(Duration.ofSeconds(1)) < 0 || maxLifetime.compareTo(Duration.ofSeconds(1)) < 0) {
            throw new IllegalArgumentException("登录空闲时间与最长有效期须至少为 1 秒");
        }
        this.clock = clock;
        this.idleTimeout = idleTimeout;
        this.maxLifetime = maxLifetime;
    }

    // 在查验密码前取版本，防止改密前开始的登录在撤销后建立有效会话。
    long revision() {
        return revision.get();
    }

    public void revokeAll(long userId) {
        revokedAt.compute(userId, (id, previous) -> revision.incrementAndGet());
    }

    void signIn(CurrentUser user, long version, HttpServletRequest request, HttpServletResponse response) {
        if (version < revokedAt.getOrDefault(user.id(), 0L)) {
            throw new BizException(ErrorCode.UNAUTHENTICATED, "请重新登录");
        }
        var session = request.getSession();
        request.changeSessionId();
        session.setMaxInactiveInterval(Math.toIntExact(idleTimeout.toSeconds()));
        csrf.saveToken(null, request, response);
        var authorities = user.mustChangePassword() ? List.<SimpleGrantedAuthority>of()
                : List.of(new SimpleGrantedAuthority("ROLE_" + user.role()));
        var authentication = UsernamePasswordAuthenticationToken.authenticated(user, null, authorities);
        authentication.setDetails(new Lifetime(version, clock.instant()));
        var context = SecurityContextHolder.createEmptyContext();
        context.setAuthentication(authentication);
        SecurityContextHolder.setContext(context);
        contexts.saveContext(context, request, response);
    }

    void signOut(HttpServletRequest request) {
        SecurityContextHolder.clearContext();
        var session = request.getSession(false);
        if (session != null) session.invalidate();
    }

    void validate(HttpServletRequest request) {
        Authentication auth = SecurityContextHolder.getContext().getAuthentication();
        if (auth == null) return;
        if (!(auth.getPrincipal() instanceof CurrentUser user)
                || !(auth.getDetails() instanceof Lifetime lifetime)
                || lifetime.version < revokedAt.getOrDefault(user.id(), 0L)
                || !lifetime.valid(clock.instant())) {
            signOut(request);
        }
    }

    void recordActivity(HttpServletRequest request) {
        Authentication auth = SecurityContextHolder.getContext().getAuthentication();
        if (auth != null && auth.getDetails() instanceof Lifetime lifetime && countsAsActivity(request)) {
            lifetime.touch(clock.instant());
        }
    }

    private static boolean countsAsActivity(HttpServletRequest request) {
        if (!"GET".equals(request.getMethod())) return true;
        String path = request.getRequestURI().substring(request.getContextPath().length());
        return !path.startsWith("/api/auth/") && !path.equals("/api/health/ready")
                && !path.matches("/api/admin/knowledge-bases/[0-9]+(/documents)?")
                && !path.equals("/api/admin/channels") && !path.matches("/api/admin/channels/[0-9]+/inbox");
    }

    private final class Lifetime {
        private final long version;
        private final Instant expires;
        private Instant lastActive;

        Lifetime(long version, Instant now) {
            this.version = version;
            this.expires = now.plus(maxLifetime);
            this.lastActive = now;
        }

        synchronized boolean valid(Instant now) {
            return now.isBefore(expires) && now.isBefore(lastActive.plus(idleTimeout));
        }

        synchronized void touch(Instant now) {
            if (valid(now) && now.isAfter(lastActive)) lastActive = now;
        }
    }
}
