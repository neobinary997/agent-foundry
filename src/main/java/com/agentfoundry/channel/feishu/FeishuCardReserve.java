package com.agentfoundry.channel.feishu;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.time.Duration;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.TimeUnit;

/** A connection owns at most one unpublished placeholder. Only a reply can claim it. */
final class FeishuCardReserve implements AutoCloseable {
    private static final Logger log = LoggerFactory.getLogger(FeishuCardReserve.class);
    private final FeishuCardApi api;
    private final long lifetimeNanos;
    private boolean connected;
    private boolean closed;
    private boolean refillPending;
    private Slot available;
    private Thread worker;

    FeishuCardReserve(FeishuCardApi api) {
        this(api, Duration.ofMinutes(5));
    }

    FeishuCardReserve(FeishuCardApi api, Duration lifetime) {
        this.api = api;
        this.lifetimeNanos = lifetime.toNanos();
    }

    synchronized void connected() {
        if (closed || connected) return;
        connected = true;
        refill();
    }

    synchronized void disconnected() {
        connected = false;
        refillPending = false;
        available = null;
        notifyAll();
    }

    synchronized void refill() {
        if (!connected || available != null) return;
        if (worker != null) {
            // A previous placeholder is being retired. Wait until its owner finishes cleanup.
            refillPending = true;
            return;
        }
        Slot first = new Slot();
        try {
            worker = Thread.ofVirtual().name("feishu-card-reserve").start(() -> run(first));
            available = first;
        } catch (RejectedExecutionException ex) {
            log.debug("Feishu card precreation rejected");
        }
    }

    synchronized CompletableFuture<String> claim() {
        Slot slot = available;
        if (slot == null) return null;
        available = null;
        notifyAll();
        if (slot.ready.isDone() && slot.expiresAt - System.nanoTime() <= 0) return null;
        // Transfer ownership even during creation, so a racing reply shares the in-flight request.
        slot.claimed = true;
        return slot.ready;
    }

    private void run(Slot slot) {
        while (slot != null) {
            prepare(slot);
            slot = next();
        }
    }

    private synchronized Slot next() {
        if (refillPending && connected) {
            refillPending = false;
            available = new Slot();
            return available;
        }
        worker = null;
        return null;
    }

    private void prepare(Slot slot) {
        synchronized (this) {
            if (available != slot && !slot.claimed) return;
        }
        long start = System.nanoTime();
        String cardId;
        try {
            cardId = api.createCard(FeishuStreamingCardSink.INITIAL);
        } catch (RuntimeException ex) {
            synchronized (this) {
                if (available == slot) available = null;
                slot.ready.complete(null);
            }
            log.debug("Feishu card precreation failed");
            return;
        }
        log.debug("Feishu card precreated, createMs={}", TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start));
        if (awaitClaim(slot, cardId)) return;
        try {
            api.closeCard(cardId, 1);
        } catch (RuntimeException ex) {
            log.warn("飞书未发送卡片关闭失败");
        }
    }

    private synchronized boolean awaitClaim(Slot slot, String cardId) {
        slot.expiresAt = System.nanoTime() + lifetimeNanos;
        slot.ready.complete(cardId);
        while (available == slot) {
            long remaining = slot.expiresAt - System.nanoTime();
            if (remaining <= 0) break;
            try {
                TimeUnit.NANOSECONDS.timedWait(this, remaining);
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                break;
            }
        }
        if (available == slot) available = null;
        return slot.claimed;
    }

    @Override
    public void close() {
        Thread pending;
        synchronized (this) {
            closed = true;
            disconnected();
            pending = worker;
        }
        boolean interrupted = false;
        while (pending != null && pending.isAlive()) {
            try {
                pending.join();
            } catch (InterruptedException ex) {
                interrupted = true;
            }
        }
        if (interrupted) Thread.currentThread().interrupt();
    }

    private static final class Slot {
        private final CompletableFuture<String> ready = new CompletableFuture<>();
        private long expiresAt;
        private boolean claimed;
    }
}
