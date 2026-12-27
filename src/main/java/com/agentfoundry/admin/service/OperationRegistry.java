package com.agentfoundry.admin.service;

import com.agentfoundry.auth.CurrentUser;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.common.concurrent.CancellationToken;
import jakarta.annotation.PreDestroy;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.util.concurrent.ConcurrentHashMap;
import java.util.regex.Pattern;

@Component
public class OperationRegistry {

    private static final Pattern OPERATION_ID_PATTERN = Pattern.compile("^[A-Za-z0-9_-]{8,64}$");
    private static final long PRE_CANCEL_TTL_NANOS = Duration.ofSeconds(15).toNanos();
    private static final int MAX_PRE_CANCEL_ENTRIES = 1024;

    private final ConcurrentHashMap<String, CancellationToken> active = new ConcurrentHashMap<>();
    private final ConcurrentHashMap<String, Long> preCancelled = new ConcurrentHashMap<>();

    public Registration register(CurrentUser user, String rawOperationId) {
        if (user == null || rawOperationId == null || rawOperationId.isBlank()) {
            return Registration.untracked(CancellationToken.none());
        }
        return register(user.id(), rawOperationId);
    }

    public Registration register(long userId, String rawOperationId) {
        if (rawOperationId == null || rawOperationId.isBlank()) {
            return Registration.untracked(CancellationToken.none());
        }
        String key = buildKey(userId, validateOperationId(rawOperationId));
        CancellationToken token = new CancellationToken();
        if (active.putIfAbsent(key, token) != null) {
            throw new BizException(ErrorCode.CONFLICT, "操作标识重复，请重试");
        }
        Long preCancelDeadline = preCancelled.remove(key);
        if (preCancelDeadline != null && preCancelDeadline >= System.nanoTime()) {
            token.cancel();
        }
        return new Registration(key, token, active);
    }

    public boolean cancel(long userId, String rawOperationId) {
        String key = buildKey(userId, validateOperationId(rawOperationId));
        CancellationToken token = active.get(key);
        if (token != null) {
            token.cancel();
            return true;
        }
        recordPreCancel(key);
        return false;
    }

    @PreDestroy
    public void cancelAll() {
        for (CancellationToken token : active.values()) {
            token.cancel();
        }
        active.clear();
        preCancelled.clear();
    }

    private void recordPreCancel(String key) {
        long now = System.nanoTime();
        if (preCancelled.size() >= MAX_PRE_CANCEL_ENTRIES) {
            preCancelled.entrySet().removeIf(entry -> entry.getValue() < now);
            if (preCancelled.size() >= MAX_PRE_CANCEL_ENTRIES) {
                preCancelled.clear();
            }
        }
        preCancelled.put(key, now + PRE_CANCEL_TTL_NANOS);
    }

    private static String validateOperationId(String rawOperationId) {
        String trimmed = rawOperationId == null ? "" : rawOperationId.trim();
        if (!OPERATION_ID_PATTERN.matcher(trimmed).matches()) {
            throw new BizException(ErrorCode.BAD_REQUEST, "无效的操作标识");
        }
        return trimmed;
    }

    private static String buildKey(long userId, String operationId) {
        return userId + ":" + operationId;
    }

    public static final class Registration implements AutoCloseable {
        private final String key;
        private final CancellationToken token;
        private final ConcurrentHashMap<String, CancellationToken> active;

        private Registration(String key, CancellationToken token, ConcurrentHashMap<String, CancellationToken> active) {
            this.key = key;
            this.token = token;
            this.active = active;
        }

        private static Registration untracked(CancellationToken token) {
            return new Registration(null, token, null);
        }

        public CancellationToken token() {
            return token;
        }

        @Override
        public void close() {
            if (key != null && active != null) {
                active.remove(key, token);
            }
        }
    }
}
