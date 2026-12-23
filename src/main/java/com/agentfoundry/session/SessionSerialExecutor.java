package com.agentfoundry.session;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.DisposableBean;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.util.Map;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

@Component
public class SessionSerialExecutor implements DisposableBean {

    private static final Logger log = LoggerFactory.getLogger(SessionSerialExecutor.class);
    public static final int DEFAULT_MAX_QUEUE_SIZE = 10;
    public static final Duration DEFAULT_IDLE_TTL = Duration.ofMinutes(30);

    private final int maxQueueSize;
    private final long idleTtlNanos;
    private final ConcurrentHashMap<String, SessionActor> actors = new ConcurrentHashMap<>();
    private final ExecutorService virtualExecutor = Executors.newVirtualThreadPerTaskExecutor();
    private final ScheduledExecutorService cleanupScheduler;

    public SessionSerialExecutor() {
        this(DEFAULT_MAX_QUEUE_SIZE, DEFAULT_IDLE_TTL, true);
    }

    public SessionSerialExecutor(int maxQueueSize, Duration idleTtl, boolean startCleanupScheduler) {
        this.maxQueueSize = Math.max(1, maxQueueSize);
        this.idleTtlNanos = idleTtl != null ? idleTtl.toNanos() : DEFAULT_IDLE_TTL.toNanos();
        if (startCleanupScheduler) {
            this.cleanupScheduler = Executors.newSingleThreadScheduledExecutor(r -> {
                Thread t = new Thread(r, "session-actor-cleanup");
                t.setDaemon(true);
                return t;
            });
            this.cleanupScheduler.scheduleAtFixedRate(this::evictIdleActors, 5, 5, TimeUnit.MINUTES);
        } else {
            this.cleanupScheduler = null;
        }
    }

    public boolean submit(String sessionKey, Runnable task) {
        while (true) {
            SessionActor actor = actors.computeIfAbsent(sessionKey, key -> new SessionActor(maxQueueSize));
            if (actor.tryEnqueue(task)) {
                actor.scheduleIfIdle(virtualExecutor);
                return true;
            }
            if (actor.isEvicted()) {
                actors.remove(sessionKey, actor);
                continue;
            }
            return false;
        }
    }

    public int evictIdleActors() {
        long now = System.nanoTime();
        int evictedCount = 0;
        for (Map.Entry<String, SessionActor> entry : actors.entrySet()) {
            SessionActor actor = entry.getValue();
            if (actor.tryMarkEvictedIfIdle(now, idleTtlNanos)) {
                if (actors.remove(entry.getKey(), actor)) {
                    evictedCount++;
                }
            }
        }
        return evictedCount;
    }

    public int activeActorCount() {
        return actors.size();
    }

    @Override
    public void destroy() {
        if (cleanupScheduler != null) {
            cleanupScheduler.shutdownNow();
        }
        virtualExecutor.shutdown();
    }

    private static final class SessionActor {
        private final ArrayBlockingQueue<Runnable> queue;
        private final AtomicBoolean running = new AtomicBoolean(false);
        private volatile boolean evicted = false;
        private volatile long lastActiveNanos = System.nanoTime();

        private SessionActor(int capacity) {
            this.queue = new ArrayBlockingQueue<>(capacity);
        }

        private synchronized boolean tryEnqueue(Runnable task) {
            if (evicted) {
                return false;
            }
            boolean accepted = queue.offer(task);
            if (accepted) {
                lastActiveNanos = System.nanoTime();
            }
            return accepted;
        }

        private void scheduleIfIdle(ExecutorService executor) {
            if (running.compareAndSet(false, true)) {
                executor.execute(this::drainLoop);
            }
        }

        private void drainLoop() {
            try {
                while (true) {
                    Runnable next = queue.poll();
                    if (next == null) {
                        running.set(false);
                        lastActiveNanos = System.nanoTime();
                        // Re-check to prevent lost wakeup if an item was enqueued right before running.set(false)
                        if (!queue.isEmpty() && running.compareAndSet(false, true)) {
                            continue;
                        }
                        return;
                    }
                    lastActiveNanos = System.nanoTime();
                    try {
                        next.run();
                    } catch (Throwable ex) {
                        log.error("Unhandled error in session actor task: {}", ex.getMessage(), ex);
                    }
                    lastActiveNanos = System.nanoTime();
                }
            } finally {
                lastActiveNanos = System.nanoTime();
            }
        }

        private synchronized boolean tryMarkEvictedIfIdle(long nowNanos, long idleTtlNanos) {
            if (!evicted && !running.get() && queue.isEmpty() && (nowNanos - lastActiveNanos) >= idleTtlNanos) {
                evicted = true;
                return true;
            }
            return false;
        }

        private boolean isEvicted() {
            return evicted;
        }
    }
}
