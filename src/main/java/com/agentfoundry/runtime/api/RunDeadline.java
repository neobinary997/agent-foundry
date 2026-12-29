package com.agentfoundry.runtime.api;

import java.util.Objects;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/** One monotonic time budget, optionally started before context preparation. */
public final class RunDeadline implements AutoCloseable {
    private final long start = System.nanoTime();
    private final long deadline;
    private final CancellationToken token;
    private final AtomicBoolean open = new AtomicBoolean(true);
    private final Thread timer;
    private volatile boolean timedOut;

    public RunDeadline(int seconds, CancellationToken token) {
        if (seconds <= 0) throw new IllegalArgumentException("超时时间必须为正数");
        this.token = Objects.requireNonNull(token);
        deadline = start + TimeUnit.SECONDS.toNanos(seconds);
        timer = Thread.ofVirtual().name("run-deadline").start(() -> {
            try {
                TimeUnit.NANOSECONDS.sleep(deadline - System.nanoTime());
                expire();
            } catch (InterruptedException done) {
                Thread.currentThread().interrupt();
            }
        });
    }

    private void expire() {
        if (open.compareAndSet(true, false) && !token.isCancelled()) {
            timedOut = true;
            token.cancel();
        }
    }

    public boolean stopped() {
        if (!token.isCancelled() && System.nanoTime() - deadline >= 0) expire();
        return token.isCancelled() || timedOut;
    }

    public long deadlineNanos() { return deadline; }
    public long elapsedMs() { return Math.max(1, TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start)); }
    public boolean timedOut() { return timedOut; }
    public CancellationToken token() { return token; }

    @Override
    public void close() {
        if (open.compareAndSet(true, false)) timer.interrupt();
    }
}
