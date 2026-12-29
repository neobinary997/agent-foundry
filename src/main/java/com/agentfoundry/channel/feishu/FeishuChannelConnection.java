package com.agentfoundry.channel.feishu;

import com.agentfoundry.channel.ChannelConnection;
import com.agentfoundry.channel.ChannelCredentials;
import com.agentfoundry.channel.ChannelMessage;
import com.agentfoundry.channel.StreamingReplySink;
import com.lark.oapi.event.EventDispatcher;
import com.lark.oapi.service.im.ImService;
import com.lark.oapi.service.im.v1.model.P2MessageReceiveV1;
import com.lark.oapi.ws.Client;
import tools.jackson.databind.ObjectMapper;

import java.lang.reflect.Field;
import java.util.concurrent.ExecutorService;
import java.util.function.Consumer;

final class FeishuChannelConnection implements ChannelConnection {
    private final ChannelCredentials credentials;
    private final FeishuHttpApi api;
    private final FeishuMessageMapper mapper;
    private final FeishuCardReserve reserve;
    private Client client;
    private boolean started;
    private volatile boolean closed;

    FeishuChannelConnection(ChannelCredentials credentials, FeishuHttpApi api, ObjectMapper json, boolean precreate) {
        this.credentials = credentials;
        this.api = api;
        this.mapper = new FeishuMessageMapper(json);
        this.reserve = precreate ? new FeishuCardReserve(api) : null;
    }

    @Override
    public void start(Consumer<ChannelMessage> inbound, Consumer<String> status) {
        synchronized (this) {
            if (started || closed) {
                throw new IllegalStateException("飞书连接不可启动");
            }
            started = true;
        }
        try {
            String botId = api.botOpenId();
            var dispatcher = new EventDispatcher.Builder("", "")
                    .onP2MessageReceiveV1(new ImService.P2MessageReceiveV1Handler() {
                        @Override
                        public void handle(P2MessageReceiveV1 event) {
                            if (closed) {
                                return;
                            }
                            ChannelMessage message = mapper.map(event, botId);
                            if (message != null && !closed) {
                                inbound.accept(message);
                            }
                        }
                    }).build();
            Client ws = new Client.Builder(credentials.appId(), credentials.appSecret())
                    .eventHandler(dispatcher)
                    .onReconnecting(() -> report(status, "CONNECTING"))
                    .onReconnected(() -> report(status, "CONNECTED"))
                    .build();
            synchronized (this) {
                if (closed) {
                    dispose(ws);
                    throw new IllegalStateException("飞书连接已关闭");
                }
                client = ws;
            }
            ws.start();
            ws.awaitReady(30_000);
            synchronized (this) {
                if (closed) {
                    dispose(ws);
                    throw new IllegalStateException("飞书连接已关闭");
                }
                report(status, "CONNECTED");
            }
        } catch (Exception ex) {
            close();
            if (ex instanceof InterruptedException) {
                Thread.currentThread().interrupt();
            }
            throw new IllegalStateException("飞书连接启动失败");
        }
    }

    private synchronized void report(Consumer<String> status, String value) {
        if (!closed) {
            status.accept(value);
            if (reserve != null) {
                if ("CONNECTED".equals(value)) reserve.connected();
                else reserve.disconnected();
            }
        }
    }

    @Override
    public Draft prepareReply(String messageId, String chatId) {
        return FeishuStreamingCardSink.prepare(api, messageId, chatId, reserve);
    }

    @Override
    public StreamingReplySink reply(String messageId, String chatId) {
        return new FeishuStreamingCardSink(api, messageId, chatId, reserve);
    }

    @Override
    public void sendText(String messageId, String chatId, String text) {
        api.sendText(messageId, chatId, text);
    }

    @Override
    public String senderName(String senderId) {
        return api.senderName(senderId);
    }

    @Override
    public void close() {
        Client ws;
        synchronized (this) {
            closed = true;
            if (reserve != null) reserve.disconnected();
            ws = client;
            client = null;
        }
        try {
            if (ws != null) dispose(ws);
        } finally {
            if (reserve != null) reserve.close();
        }
    }

    private static void dispose(Client ws) {
        try {
            ws.close();
        } finally {
            // SDK 2.8.5 closes the socket but leaves its fixed thread pool running.
            try {
                Field field = Client.class.getDeclaredField("executor");
                field.setAccessible(true);
                ((ExecutorService) field.get(ws)).shutdownNow();
            } catch (ReflectiveOperationException ex) {
                throw new IllegalStateException("飞书连接资源释放失败");
            }
        }
    }
}
