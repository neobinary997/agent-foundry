package com.agentfoundry.auth;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.persistence.entity.SysUserEntity;
import com.agentfoundry.persistence.mapper.SysUserMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Clock;
import java.time.Duration;
import java.time.LocalDateTime;
import java.time.temporal.ChronoUnit;
import java.util.LinkedHashMap;
import java.util.UUID;

@Service
public class AccountAuthentication {

    private static final int LIMIT = 5;
    private static final int MAX_UNKNOWN_USERS = 4096;
    private static final Duration LOCK_TIME = Duration.ofMinutes(15);

    private final SysUserMapper users;
    private final PasswordCodec passwords;
    private final Clock clock;
    private final LoginEvents events;
    private final String dummyHash;
    private final LinkedHashMap<String, UnknownAttempts> unknown = new LinkedHashMap<>();

    public AccountAuthentication(SysUserMapper users, PasswordCodec passwords, Clock clock, LoginEvents events) {
        this.users = users;
        this.passwords = passwords;
        this.clock = clock;
        this.events = events;
        this.dummyHash = passwords.encode(UUID.randomUUID().toString());
    }

    @Transactional
    public LoginAttempt login(String username, String password, String sourceIp) {
        String normalized;
        try {
            normalized = UsernamePolicy.normalize(username);
        } catch (IllegalArgumentException e) {
            throw badRequest("账号格式无效");
        }
        if (password == null || password.isEmpty()) {
            throw badRequest("请填写密码");
        }
        SysUserEntity user = users.findByUsernameForUpdate(normalized);
        boolean matches = passwords.matches(password, user == null ? dummyHash : user.getPasswordHash());
        LocalDateTime now = now();
        if (user == null) {
            return events.failure(unknownAttempt(normalized, now), sourceIp);
        }
        LocalDateTime until = user.getLockedUntil();
        if (until != null && until.isAfter(now)) {
            return events.failure(locked(user.getId(), normalized, "RATE_LIMITED", now, until), sourceIp);
        }
        if (!Boolean.TRUE.equals(user.getEnabled()) || !matches) {
            int failures = until == null ? user.getFailedLoginCount() + 1 : 1;
            user.setFailedLoginCount(failures);
            user.setLockedUntil(failures >= LIMIT ? now.plus(LOCK_TIME) : null);
            LoginAttempt attempt = failures >= LIMIT
                    ? locked(user.getId(), normalized, "LIMIT_REACHED", now, user.getLockedUntil())
                    : new LoginAttempt(user.getId(), normalized, null,
                            Boolean.TRUE.equals(user.getEnabled()) ? "BAD_CREDENTIALS" : "DISABLED", 0);
            events.failure(attempt, sourceIp);
            requireUpdate(users.updateLoginState(user));
            return attempt;
        }
        user.setFailedLoginCount(0);
        user.setLockedUntil(null);
        user.setLastLoginAt(now);
        requireUpdate(users.updateLoginState(user));
        return new LoginAttempt(user.getId(), normalized, new CurrentUser(user.getId(), user.getUsername(),
                user.getDisplayName(), user.getRole(), Boolean.TRUE.equals(user.getMustChangePassword())), null, 0);
    }

    public CurrentUser currentProfile(CurrentUser user) {
        var profile = users.findById(user.id());
        if (profile == null || !Boolean.TRUE.equals(profile.getEnabled())) {
            throw new BizException(ErrorCode.UNAUTHENTICATED, "请重新登录");
        }
        // 改名不撤销登录，恢复身份时只刷新显示名，授权仍以当前会话为准。
        return new CurrentUser(user.id(), user.username(), profile.getDisplayName(),
                user.role(), user.mustChangePassword());
    }

    @Transactional
    public void changePassword(long userId, String currentPassword, String newPassword) {
        if (currentPassword == null || currentPassword.isEmpty() || newPassword == null || newPassword.isEmpty()) {
            throw badRequest("请填写原密码和新密码");
        }
        SysUserEntity user = users.findByIdForUpdate(userId);
        if (user == null || !Boolean.TRUE.equals(user.getEnabled())) {
            throw new BizException(ErrorCode.UNAUTHENTICATED, "请重新登录");
        }
        if (!passwords.matches(currentPassword, user.getPasswordHash())) {
            throw new BizException(ErrorCode.CURRENT_PASSWORD_INVALID, "原密码错误");
        }
        if (currentPassword.equals(newPassword)) {
            throw badRequest("新密码须与原密码不同");
        }
        String hash;
        try {
            hash = passwords.encode(newPassword);
        } catch (IllegalArgumentException e) {
            throw badRequest("新密码不符合密码规则");
        }
        user.setPasswordHash(hash);
        user.setMustChangePassword(false);
        user.setFailedLoginCount(0);
        user.setLockedUntil(null);
        requireUpdate(users.updatePassword(user));
    }

    private synchronized LoginAttempt unknownAttempt(String username, LocalDateTime now) {
        unknown.entrySet().removeIf(entry -> !entry.getValue().expiresAt().isAfter(now));
        UnknownAttempts previous = unknown.get(username);
        if (previous != null && previous.locked()) {
            return locked(null, username, "RATE_LIMITED", now, previous.expiresAt());
        }
        int count = previous == null ? 1 : previous.count() + 1;
        LocalDateTime expires = now.plus(LOCK_TIME);
        if (previous == null && unknown.size() >= MAX_UNKNOWN_USERS) {
            unknown.pollFirstEntry();
        }
        unknown.put(username, new UnknownAttempts(count, expires, count >= LIMIT));
        return count >= LIMIT ? locked(null, username, "LIMIT_REACHED", now, expires)
                : new LoginAttempt(null, username, null, "UNKNOWN_USER", 0);
    }

    private LocalDateTime now() {
        return LocalDateTime.ofInstant(clock.instant(), clock.getZone()).truncatedTo(ChronoUnit.MILLIS);
    }

    private static LoginAttempt locked(Long id, String username, String reason, LocalDateTime now, LocalDateTime until) {
        Duration remaining = Duration.between(now, until);
        long seconds = remaining.getSeconds() + (remaining.getNano() == 0 ? 0 : 1);
        return new LoginAttempt(id, username, null, reason, seconds);
    }

    private static void requireUpdate(int count) {
        if (count != 1) {
            throw new IllegalStateException("更新账号状态失败");
        }
    }

    private static BizException badRequest(String message) {
        return new BizException(ErrorCode.BAD_REQUEST, message);
    }

    private record UnknownAttempts(int count, LocalDateTime expiresAt, boolean locked) {
    }
}
