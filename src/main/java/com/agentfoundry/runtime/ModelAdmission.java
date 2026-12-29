package com.agentfoundry.runtime;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.gateway.LlmApiException;

import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;

/** Limit the number of active model requests and waiting callers per endpoint. */
final class ModelAdmission {
    static final int MAX_ACTIVE = 16;
    static final int MAX_WAITING = 48;
    private final int maxActive;
    private final int maxInFlight;

    ModelAdmission() {
        this(MAX_ACTIVE, MAX_WAITING);
    }

    ModelAdmission(int active, int waiting) {
        if (active < 1 || waiting < 0) throw new IllegalArgumentException("模型并发必须为正，排队数不能为负");
        this.maxActive = active;
        this.maxInFlight = Math.addExact(active, waiting);
    }

    private final ConcurrentHashMap<String, Endpoint> endpoints = new ConcurrentHashMap<>();

    private final class Endpoint {
        final Semaphore permits = new Semaphore(maxActive, true);
        int references;
    }

    interface Permit extends AutoCloseable {
        @Override
        void close();
    }

    Permit acquire(String endpoint, long deadlineNanos, CancellationToken token) {
        Endpoint state = endpoints.compute(endpoint, (key, current) -> {
            var value = current == null ? new Endpoint() : current;
            if (value.references >= maxInFlight) {
                throw new LlmApiException(429, false, "模型请求队列已满，请稍后重试");
            }
            value.references++;
            return value;
        });
        boolean acquired = false;
        try {
            while (!token.isCancelled()) {
                long remaining = deadlineNanos - System.nanoTime();
                if (remaining <= 0) break;
                if (state.permits.tryAcquire(Math.min(remaining, TimeUnit.MILLISECONDS.toNanos(25)),
                        TimeUnit.NANOSECONDS)) {
                    acquired = true;
                    return () -> {
                        state.permits.release();
                        releaseReference(endpoint);
                    };
                }
            }
            throw new LlmApiException(0, false, token.isCancelled() ? "请求已取消" : "模型排队超时");
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new LlmApiException(0, false, "模型请求等待中断", ex);
        } finally {
            if (!acquired) releaseReference(endpoint);
        }
    }

    private void releaseReference(String endpoint) {
        endpoints.computeIfPresent(endpoint, (key, state) -> --state.references == 0 ? null : state);
    }
}
