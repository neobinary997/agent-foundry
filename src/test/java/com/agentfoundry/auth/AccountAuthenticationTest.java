package com.agentfoundry.auth;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.persistence.entity.SysUserEntity;
import com.agentfoundry.persistence.mapper.SysUserMapper;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.time.Clock;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.concurrent.Callable;
import java.util.concurrent.Executors;
import java.util.concurrent.locks.ReentrantLock;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.*;

class AccountAuthenticationTest {

    private final SysUserMapper users = mock(SysUserMapper.class);
    private final PasswordCodec passwords = mock(PasswordCodec.class);
    private final MutableClock clock = new MutableClock();
    private final SysUserEntity user = new SysUserEntity();
    private AccountAuthentication authentication;

    @BeforeEach
    void setUp() {
        user.setId(1L);
        user.setUsername("alice");
        user.setDisplayName("Alice");
        user.setRole("ADMIN");
        user.setEnabled(true);
        user.setMustChangePassword(true);
        user.setPasswordHash("hash");
        user.setFailedLoginCount(0);
        when(passwords.encode(anyString())).thenReturn("new-hash");
        when(passwords.matches(anyString(), anyString())).thenAnswer(i ->
                i.getArgument(0).equals("correct") && i.getArgument(1).equals("hash"));
        when(users.findByUsernameForUpdate("alice")).thenReturn(user);
        when(users.findByIdForUpdate(1L)).thenReturn(user);
        when(users.updateLoginState(any())).thenReturn(1);
        when(users.updatePassword(any())).thenReturn(1);
        authentication = new AccountAuthentication(users, passwords, clock, new LoginEvents(event -> {}, clock));
    }

    @Test
    void locksAtFiveWithoutExtensionAndResetsAtExpiry() {
        for (int i = 0; i < 4; i++) {
            assertThat(authentication.login(" ALICE ", "wrong", "127.0.0.1").reasonCode()).isEqualTo("BAD_CREDENTIALS");
        }
        LoginAttempt limit = authentication.login("alice", "wrong", "127.0.0.1");
        assertThat(limit.reasonCode()).isEqualTo("LIMIT_REACHED");
        assertThat(limit.retryAfterSeconds()).isEqualTo(900);
        LocalDateTime until = user.getLockedUntil();
        clock.advanceMillis(1500);
        LoginAttempt limited = authentication.login("alice", "correct", "127.0.0.1");
        assertThat(limited.reasonCode()).isEqualTo("RATE_LIMITED");
        assertThat(limited.retryAfterSeconds()).isEqualTo(899);
        assertThat(user.getLockedUntil()).isEqualTo(until);
        clock.advanceMillis(898500);
        assertThat(authentication.login("alice", "wrong", "127.0.0.1").reasonCode()).isEqualTo("BAD_CREDENTIALS");
        assertThat(user.getFailedLoginCount()).isEqualTo(1);
        LoginAttempt success = authentication.login("alice", "correct", "127.0.0.1");
        assertThat(success.user()).isEqualTo(new CurrentUser(1, "alice", "Alice", "ADMIN", true));
        assertThat(success.reasonCode()).isNull();
        assertThat(user.getFailedLoginCount()).isZero();
        assertThat(user.getLockedUntil()).isNull();
        assertThat(user.getLastLoginAt()).isEqualTo(LocalDateTime.ofInstant(clock.instant(), ZoneOffset.UTC));
    }

    @Test
    void unknownAndDisabledHaveSameThresholdAndPerformHashCheck() {
        user.setEnabled(false);
        for (int i = 0; i < 4; i++) {
            assertThat(authentication.login("missing", "wrong", "127.0.0.1").reasonCode()).isEqualTo("UNKNOWN_USER");
            assertThat(authentication.login("alice", "correct", "127.0.0.1").reasonCode()).isEqualTo("DISABLED");
        }
        assertThat(authentication.login("missing", "wrong", "127.0.0.1").reasonCode()).isEqualTo("LIMIT_REACHED");
        assertThat(authentication.login("alice", "correct", "127.0.0.1").reasonCode()).isEqualTo("LIMIT_REACHED");
        clock.advanceMillis(899001);
        assertThat(authentication.login("missing", "wrong", "127.0.0.1").retryAfterSeconds()).isEqualTo(1);
        clock.advanceMillis(999);
        assertThat(authentication.login("missing", "wrong", "127.0.0.1").reasonCode()).isEqualTo("UNKNOWN_USER");
        verify(passwords, times(7)).matches(eq("wrong"), eq("new-hash"));
    }

    @Test
    void continuousFailuresAcrossFifteenMinutesHaveTheSameThreshold() {
        for (int i = 0; i < 4; i++) {
            authentication.login("missing", "wrong", "127.0.0.1");
            authentication.login("alice", "wrong", "127.0.0.1");
            clock.advanceMillis(5 * 60_000);
        }
        assertThat(authentication.login("alice", "wrong", "127.0.0.1").retryAfterSeconds()).isEqualTo(900);
        assertThat(authentication.login("missing", "wrong", "127.0.0.1").retryAfterSeconds()).isEqualTo(900);
    }

    @Test
    void changePasswordValidatesAndClearsState() {
        user.setFailedLoginCount(5);
        user.setLockedUntil(LocalDateTime.now(clock));
        assertThatThrownBy(() -> authentication.changePassword(1, "wrong", "replacement"))
                .isInstanceOfSatisfying(BizException.class,
                        e -> assertThat(e.errorCode()).isEqualTo(ErrorCode.CURRENT_PASSWORD_INVALID));
        assertThatThrownBy(() -> authentication.changePassword(1, "correct", "correct"))
                .isInstanceOfSatisfying(BizException.class,
                        e -> assertThat(e.errorCode()).isEqualTo(ErrorCode.BAD_REQUEST));
        authentication.changePassword(1, "correct", "replacement");
        assertThat(user.getPasswordHash()).isEqualTo("new-hash");
        assertThat(user.getMustChangePassword()).isFalse();
        assertThat(user.getFailedLoginCount()).isZero();
        assertThat(user.getLockedUntil()).isNull();
        verify(users).updatePassword(user);
        user.setEnabled(false);
        assertThatThrownBy(() -> authentication.changePassword(1, "correct", "replacement"))
                .isInstanceOfSatisfying(BizException.class,
                        e -> assertThat(e.errorCode()).isEqualTo(ErrorCode.UNAUTHENTICATED));
    }

    @Test
    void concurrentFailuresUseLockedRowState() throws Exception {
        ReentrantLock lock = new ReentrantLock();
        when(users.findByUsernameForUpdate("alice")).thenAnswer(i -> {
            lock.lock();
            if (user.getLockedUntil() != null) {
                lock.unlock();
            }
            return user;
        });
        when(users.updateLoginState(any())).thenAnswer(i -> {
            lock.unlock();
            return 1;
        });
        try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
            var calls = new ArrayList<Callable<LoginAttempt>>();
            for (int i = 0; i < 20; i++) {
                calls.add(() -> authentication.login("alice", "wrong", "127.0.0.1"));
            }
            var results = executor.invokeAll(calls);
            var attempts = new ArrayList<LoginAttempt>();
            for (var result : results) {
                attempts.add(result.get());
            }
            assertThat(attempts.stream().filter(a -> "BAD_CREDENTIALS".equals(a.reasonCode())).count()).isEqualTo(4);
            assertThat(attempts.stream().filter(a -> "LIMIT_REACHED".equals(a.reasonCode())).count()).isEqualTo(1);
            assertThat(attempts.stream().filter(a -> "RATE_LIMITED".equals(a.reasonCode())).count()).isEqualTo(15);
        }
    }

    private static final class MutableClock extends Clock {
        private Instant instant = Instant.parse("2025-01-01T00:00:00Z");

        void advanceMillis(long millis) {
            instant = instant.plusMillis(millis);
        }

        @Override public ZoneId getZone() { return ZoneOffset.UTC; }
        @Override public Clock withZone(ZoneId zone) { return Clock.fixed(instant, zone); }
        @Override public Instant instant() { return instant; }
    }
}
