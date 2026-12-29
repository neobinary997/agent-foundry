package com.agentfoundry.channel.feishu;

import com.agentfoundry.channel.ChannelConnection;
import com.agentfoundry.channel.StreamingReplySink;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;

public final class FeishuStreamingCardSink implements StreamingReplySink {
    private static final Logger log = LoggerFactory.getLogger(FeishuStreamingCardSink.class);
    private static final long INTERVAL_NANOS = TimeUnit.MILLISECONDS.toNanos(400);
    static final String INITIAL = "⏳ 已收到，正在处理…";
    private static final String TOOL_PROGRESS = "🔧 正在调用工具…";
    private static final String FAILED = "处理失败，请稍后重试。";

    private final FeishuCardApi api;
    private final FeishuCardReserve reserve;
    private final CompletableFuture<BooleanSupplier> publish;
    private final String messageId;
    private final String chatId;
    private final Thread worker;
    private final StringBuilder body = new StringBuilder();
    private String progress = INITIAL;
    private String finalText;
    private boolean dirty;
    private boolean finished;
    private volatile boolean deliveryFailed;
    private volatile String summary = "回复处理中";
    private String pendingTool;

    public FeishuStreamingCardSink(FeishuCardApi api, String messageId, String chatId) {
        this(api, messageId, chatId, null);
    }

    FeishuStreamingCardSink(FeishuCardApi api, String messageId, String chatId, FeishuCardReserve reserve) {
        this(api, messageId, chatId, reserve, CompletableFuture.completedFuture(() -> true));
    }

    static ChannelConnection.Draft prepare(FeishuCardApi api, String messageId, String chatId, FeishuCardReserve reserve) {
        var publish = new CompletableFuture<BooleanSupplier>();
        var sink = new FeishuStreamingCardSink(api, messageId, chatId, reserve, publish);
        return new ChannelConnection.Draft() {
            public StreamingReplySink publish(BooleanSupplier current) {
                if (!publish.complete(current)) throw new IllegalStateException("卡片已处理");
                return sink;
            }

            public void close() {
                if (publish.complete(null)) sink.close();
            }
        };
    }

    private FeishuStreamingCardSink(FeishuCardApi api, String messageId, String chatId,
                                    FeishuCardReserve reserve, CompletableFuture<BooleanSupplier> publish) {
        this.publish = publish;
        this.api = api;
        this.reserve = reserve;
        this.messageId = messageId;
        this.chatId = chatId;
        this.worker = Thread.ofVirtual().name("feishu-card-reply").start(this::deliver);
    }

    @Override
    public synchronized void onTextDelta(String delta) {
        if (finished || delta == null || delta.isEmpty()) {
            return;
        }
        body.append(delta);
        progress = "";
        dirty = true;
        notifyAll();
    }

    @Override
    public synchronized void onToolProgress(String safeToolName) {
        if (finished) {
            return;
        }
        pendingTool = safeToolName != null && safeToolName.matches("[a-zA-Z0-9_.-]{1,64}")
                ? "🔧 正在调用工具：`" + safeToolName + "`…" : TOOL_PROGRESS;
        progress = pendingTool;
        dirty = true;
        notifyAll();
    }

    @Override
    public synchronized void onCompleted(String text) {
        if (finished) {
            return;
        }
        finalText = text;
        finished = true;
        notifyAll();
    }

    @Override
    public synchronized void onFailed(String safeUserMessage) {
        if (finished) {
            return;
        }
        finalText = safeUserMessage == null || safeUserMessage.isBlank() ? FAILED : safeUserMessage;
        finished = true;
        notifyAll();
    }

    @Override
    public void close() {
        synchronized (this) {
            if (!finished) {
                finalText = body.isEmpty() ? FAILED : body.toString();
                finished = true;
                notifyAll();
            }
        }
        boolean interrupted = false;
        while (worker.isAlive()) {
            try {
                worker.join();
            } catch (InterruptedException ex) {
                interrupted = true;
            }
        }
        if (interrupted) {
            Thread.currentThread().interrupt();
        }
        if (deliveryFailed) {
            throw new IllegalStateException("飞书回复发送失败");
        }
    }

    @Override
    public String deliverySummary() {
        return summary;
    }

    private boolean canSend(boolean sent) {
        BooleanSupplier current = publish.join();
        if (current == null) return false; // Abandoned draft.
        if (current.getAsBoolean()) return true;
        deliveryFailed = true;
        summary = sent ? "已发送卡片，渠道连接已更换，停止更新" : "渠道连接已更换，未发送";
        return false;
    }

    private void deliver() {
        long start = System.nanoTime();
        String cardId = null;
        String stage = "创建卡片";
        String reason = "";
        String route = "";
        String closeStatus = "无需关流";
        boolean uncertainSend = false;
        int sequence = 0;
        int toolUpdates = 0;
        try {
            var pending = reserve == null ? null : reserve.claim();
            if (pending != null) cardId = pending.join();
            boolean precreated = cardId != null;
            if (!precreated) cardId = api.createCard(INITIAL);
            long cardReady = System.nanoTime();
            if (!canSend(false)) return;
            stage = "发送卡片";
            long sending = System.nanoTime();
            route = api.sendCardWithRoute(messageId, chatId, cardId, publish.join());
            long sent = System.nanoTime();
            log.debug("Feishu card sent, draftToSendMs={}, precreated={}, cardReadyMs={}, sendMs={}",
                    TimeUnit.NANOSECONDS.toMillis(sent - start), precreated,
                    TimeUnit.NANOSECONDS.toMillis(cardReady - start), TimeUnit.NANOSECONDS.toMillis(sent - sending));
            if (reserve != null) reserve.refill();
            stage = "更新卡片";
            long nextUpdate = System.nanoTime();
            String lastSent = null;
            updates: while (true) {
                String content;
                boolean terminal;
                boolean showingTool;
                synchronized (this) {
                    while (true) {
                        // A successful update already displayed the final body. Closing does not require another PUT.
                        if (finished && pendingTool == null && lastSent != null && lastSent.equals(finalText)) {
                            break updates;
                        }
                        boolean ready = finished || dirty || pendingTool != null;
                        long delay = nextUpdate - System.nanoTime();
                        if (ready && delay <= 0) {
                            break;
                        }
                        if (delay > 0) {
                            TimeUnit.NANOSECONDS.timedWait(this, delay);
                        } else {
                            wait();
                        }
                    }
                    terminal = finished && pendingTool == null;
                    showingTool = pendingTool != null;
                    if (showingTool) {
                        content = body.isEmpty() ? pendingTool : body + "\n\n" + pendingTool;
                        pendingTool = null;
                    } else {
                        content = terminal ? finalText : render();
                    }
                    dirty = showingTool && progress.isEmpty();
                }
                String display = content == null || content.isBlank() ? FAILED : content;
                if (!canSend(true)) return;
                api.updateCard(cardId, display, ++sequence);
                lastSent = showingTool ? null : display;
                if (showingTool) {
                    toolUpdates++;
                }
                nextUpdate = System.nanoTime() + INTERVAL_NANOS;
                if (terminal) {
                    break;
                }
            }
        } catch (RuntimeException ex) {
            reason = describe(stage, ex);
            uncertainSend = stage.equals("发送卡片") && ex instanceof FeishuApiException failure && failure.uncertain();
            log.warn("飞书流式卡片处理失败");
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            reason = "卡片更新中断";
        } finally {
            if (cardId != null) {
                try {
                    api.closeCard(cardId, ++sequence);
                    closeStatus = "关流成功";
                    log.debug("Feishu card closed, draftToCloseMs={}", TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start));
                } catch (RuntimeException ex) {
                    closeStatus = describe("关流", ex);
                    log.warn("飞书流式卡片关闭失败");
                }
            }
        }
        // A draft may fail to initialize before its connection is revalidated. Never fall back on abandonment.
        if (publish.join() == null) return;
        if (reason.isEmpty()) {
            String tools = toolUpdates > 0 ? "，工具进度 " + toolUpdates + " 次" : "";
            summary = bounded("流式卡片，" + route + "，更新 " + (sequence - 1) + " 次" + tools + "，" + closeStatus);
            return;
        }
        if (uncertainSend) {
            deliveryFailed = true;
            summary = bounded("发送失败，卡片发送结果不确定，未重复发送，" + reason + "，" + closeStatus);
            return;
        }
        String text;
        synchronized (this) {
            boolean interrupted = false;
            while (!finished) {
                try {
                    wait();
                } catch (InterruptedException ex) {
                    interrupted = true;
                }
            }
            text = finalText;
            if (interrupted) {
                Thread.currentThread().interrupt();
            }
        }
        if (!canSend(!route.isEmpty())) return;
        try {
            String textRoute = api.sendTextWithRoute(messageId, chatId,
                    text == null || text.isBlank() ? FAILED : text, publish.join());
            summary = bounded("降级文本，" + textRoute + "，" + reason + "，" + closeStatus);
        } catch (RuntimeException ex) {
            deliveryFailed = true;
            summary = bounded("发送失败，" + reason + "，" + describe("发送文本", ex) + "，" + closeStatus);
            log.warn("飞书普通文本回复发送失败");
        }
    }

    private static String describe(String stage, RuntimeException ex) {
        if (ex instanceof FeishuApiException failure && failure.code() > 0) {
            return stage + "失败（飞书错误码 " + failure.code() + "）";
        }
        return stage + "失败";
    }

    private static String bounded(String value) {
        return value.length() <= 150 ? value : value.substring(0, 150);
    }

    private String render() {
        if (progress.isEmpty()) {
            return body.toString();
        }
        return body.isEmpty() ? progress : body + "\n\n" + progress;
    }
}
