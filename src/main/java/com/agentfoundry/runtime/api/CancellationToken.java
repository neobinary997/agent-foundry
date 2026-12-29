package com.agentfoundry.runtime.api;

import java.util.ArrayList;
import java.util.List;

public final class CancellationToken {

    private volatile boolean cancelled;
    private final List<Runnable> listeners = new ArrayList<>();

    public static CancellationToken none() {
        return new CancellationToken();
    }

    public boolean isCancelled() {
        return cancelled;
    }

    public void cancel() {
        List<Runnable> callbacks;
        synchronized (this) {
            if (cancelled) return;
            cancelled = true;
            callbacks = List.copyOf(listeners);
            listeners.clear();
        }
        for (Runnable callback : callbacks) {
            try {
                callback.run();
            } catch (RuntimeException ignored) {
                // One failing callback must not prevent cancellation of the others.
            }
        }
    }

    public void onCancel(Runnable listener) {
        if (listener == null) return;
        synchronized (this) {
            if (!cancelled) {
                listeners.add(listener);
                return;
            }
        }
        listener.run();
    }

    public synchronized void removeOnCancel(Runnable listener) {
        listeners.remove(listener);
    }

    public synchronized int listenerCount() {
        return listeners.size();
    }
}
