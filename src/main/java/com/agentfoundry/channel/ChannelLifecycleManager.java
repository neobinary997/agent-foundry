package com.agentfoundry.channel;

import com.agentfoundry.agent.AgentEnabled;
import com.agentfoundry.common.crypto.CryptoService;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.stereotype.Component;
import org.springframework.transaction.event.TransactionalEventListener;
import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;
import java.util.function.Function;
import java.util.stream.Collectors;

@Component
@EnableScheduling
public class ChannelLifecycleManager {
    private static final Logger log = LoggerFactory.getLogger(ChannelLifecycleManager.class);
    private final Map<String, ChannelAdapter> adapters;
    private final ChannelMapper channels;
    private final ChannelConnections connections;
    private final ChannelInboxService inbox;
    private final CryptoService crypto;
    private final ObjectMapper json;
    private final Map<Long, ScheduledThreadPoolExecutor> workers = new ConcurrentHashMap<>();
    static final int MAX_PENDING_CALLBACKS = 128;
    private volatile boolean stopping;

    public ChannelLifecycleManager(List<ChannelAdapter> adapters, ChannelMapper channels,
                                   ChannelConnections connections, ChannelInboxService inbox,
                                   CryptoService crypto, ObjectMapper json) {
        this.adapters = adapters.stream().collect(Collectors.toMap(ChannelAdapter::type, Function.identity()));
        this.channels = channels;
        this.connections = connections;
        this.inbox = inbox;
        this.crypto = crypto;
        this.json = json;
    }

    @EventListener(ApplicationReadyEvent.class)
    public void initialize() {
        // 进程重启后无法确认外部工具是否产生了副作用，不能盲目重放。
        channels.failInterruptedMessages();
        for (var channel : channels.findEnabled()) {
            changed(new ChannelChanged(channel.getId(), false));
        }
    }

    @TransactionalEventListener
    public synchronized void onAgentEnabled(AgentEnabled event) {
        if (stopping) {
            return;
        }
        for (var channel : channels.findByAgentId(event.agentId())) {
            if (Boolean.TRUE.equals(channel.getEnabled())) {
                changed(new ChannelChanged(channel.getId(), false));
            }
        }
    }

    @TransactionalEventListener
    public synchronized void changed(ChannelChanged change) {
        if (stopping) {
            return;
        }
        long id = change.channelId();
        var worker = workers.computeIfAbsent(id, key -> {
            var executor = new ScheduledThreadPoolExecutor(1, Thread.ofVirtual().name("channel-" + key).factory());
            executor.setExecuteExistingDelayedTasksAfterShutdownPolicy(false);
            return executor;
        });
        worker.execute(() -> {
            try {
                reconcile(change, worker);
            } catch (RuntimeException e) {
                log.error("渠道配置应用失败 channelId={}, type={}", id, e.getClass().getSimpleName());
                fail(id);
            }
        });
    }

    private void reconcile(ChannelChanged change, ScheduledThreadPoolExecutor worker) {
        long id = change.channelId();
        var channel = channels.findById(id);
        if (channel == null) {
            connections.disconnect(id);
            workers.remove(id, worker);
            worker.shutdown();
            return;
        }
        if (!Boolean.TRUE.equals(channel.getEnabled())) {
            connections.disconnect(id);
            channels.updateRuntime(id, "STOPPED", null);
            return;
        }
        if (change.restart()) {
            connections.disconnect(id);
        }
        if (connections.hasConnection(id)) {
            if (connections.connected(id) != null) {
                replay(id);
            }
            return;
        }

        channels.updateRuntime(id, "CONNECTING", null);
        var credentials = json.readValue(crypto.decrypt(channel.getConfigEncrypted()), ChannelCredentials.class);
        var connection = adapters.get(channel.getType()).open(credentials);
        connections.register(id, connection, false);

        // 连接握手可能阻塞。配置更新、超时和 SDK 回调都回到各自渠道的串行队列。
        var timeout = worker.schedule(() -> {
            if (connections.current(id, connection) && connections.connected(id) == null) {
                fail(id);
            }
        }, 45, TimeUnit.SECONDS);
        var capacity = new Semaphore(MAX_PENDING_CALLBACKS, true);
        Thread.startVirtualThread(() -> {
            try {
                connection.start(message -> enqueueMessage(worker, id, connection, capacity, message), status ->
                        submit(worker, id, connection, () -> {
                            boolean ready = "CONNECTED".equals(status);
                            if (ready) {
                                timeout.cancel(false);
                            }
                            connections.register(id, connection, ready);
                            channels.updateRuntime(id, ready ? "CONNECTED" : "CONNECTING", null);
                            if (ready) {
                                replay(id);
                            }
                        }));
            } catch (Exception e) {
                submit(worker, id, connection, () -> fail(id));
            }
        });
    }

    // Apply backpressure before returning to the SDK. The callback never performs database or model work.
    private void enqueueMessage(ScheduledThreadPoolExecutor worker, long id, ChannelConnection connection,
                                Semaphore capacity, ChannelMessage message) {
        long received = System.nanoTime();
        try {
            while (!capacity.tryAcquire(50, TimeUnit.MILLISECONDS)) {
                if (stopping || !connections.current(id, connection)) return;
            }
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new java.util.concurrent.RejectedExecutionException("渠道接收已中断", ex);
        }
        // The semaphore belongs to this connection only. Discarded generations are never reused.
        submit(worker, id, connection, () -> {
            try {
                inbox.receive(id, connection, message);
            } finally {
                capacity.release();
                log.debug("Channel {} inbox callbackMs={}", id, TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - received));
            }
        });
    }

    private synchronized void submit(ScheduledThreadPoolExecutor worker, long id,
                                     ChannelConnection connection, Runnable action) {
        if (stopping || workers.get(id) != worker) {
            return;
        }
        worker.execute(() -> {
            if (connections.current(id, connection)) {
                try {
                    action.run();
                } catch (RuntimeException e) {
                    log.error("渠道事件处理失败 channelId={}, type={}", id, e.getClass().getSimpleName());
                }
            }
        });
    }

    private void replay(long id) {
        try {
            inbox.replay(id);
        } catch (RuntimeException e) {
            log.error("渠道积压消息补处理失败 channelId={}, type={}", id, e.getClass().getSimpleName());
        }
    }

    private void fail(long id) {
        try {
            connections.disconnect(id);
        } finally {
            channels.updateRuntime(id, "ERROR", "连接失败，请检查应用凭据、机器人能力、长连接配置和网络");
        }
    }

    @PreDestroy
    public void stop() {
        synchronized (this) {
            stopping = true;
        }
        workers.forEach((id, worker) -> {
            worker.execute(() -> {
                connections.disconnect(id);
                channels.updateRuntime(id, "STOPPED", null);
            });
            worker.shutdown();
        });
        workers.values().forEach(ScheduledThreadPoolExecutor::close);
    }
}
