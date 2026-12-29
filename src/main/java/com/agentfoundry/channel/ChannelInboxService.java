package com.agentfoundry.channel;

import com.agentfoundry.agent.AgentDirectory;
import com.agentfoundry.agent.AgentSummary;
import com.agentfoundry.common.concurrent.InMemoryKeyedSerialExecutor;
import com.agentfoundry.common.concurrent.KeyedSerialExecutor;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.session.ChatType;
import com.agentfoundry.session.DispatchHandle;
import com.agentfoundry.session.DispatchOutcome;
import com.agentfoundry.session.InboundMessage;
import com.agentfoundry.session.MessageDispatcher;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.function.BooleanSupplier;

@Service
public class ChannelInboxService {
    private static final Logger log = LoggerFactory.getLogger(ChannelInboxService.class);
    private final ChannelInboxMapper inbox;
    private final ChannelMapper channels;
    private final AgentDirectory agents;
    private final ChannelConnections connections;
    private final MessageDispatcher dispatcher;
    private final KeyedSerialExecutor noticeExecutor;
    private final KeyedSerialExecutor replyExecutor;
    private final boolean ownsExecutors;
    private final boolean receiveOnly;
    static final int REPLAY_BATCH = 64;
    private final Object[] locks = new Object[64];

    @Autowired
    public ChannelInboxService(ChannelInboxMapper inbox, ChannelMapper channels, AgentDirectory agents,
                               ChannelConnections connections, MessageDispatcher dispatcher,
                               @Value("${channel.receive-only:false}") boolean receiveOnly) {
        this(
                inbox,
                channels,
                agents,
                connections,
                dispatcher,
                new InMemoryKeyedSerialExecutor("channel-notice"),
                new InMemoryKeyedSerialExecutor("channel-reply"),
                true,
                receiveOnly
        );
    }

    ChannelInboxService(ChannelInboxMapper inbox, ChannelMapper channels, AgentDirectory agents,
                        ChannelConnections connections, MessageDispatcher dispatcher,
                        KeyedSerialExecutor noticeExecutor, KeyedSerialExecutor replyExecutor,
                        boolean receiveOnly) {
        this(inbox, channels, agents, connections, dispatcher, noticeExecutor, replyExecutor, false, receiveOnly);
    }

    private ChannelInboxService(ChannelInboxMapper inbox, ChannelMapper channels, AgentDirectory agents,
                                ChannelConnections connections, MessageDispatcher dispatcher,
                                KeyedSerialExecutor noticeExecutor, KeyedSerialExecutor replyExecutor,
                                boolean ownsExecutors, boolean receiveOnly) {
        this.receiveOnly = receiveOnly;
        this.inbox = inbox;
        this.channels = channels;
        this.agents = agents;
        this.connections = connections;
        this.dispatcher = dispatcher;
        this.noticeExecutor = noticeExecutor;
        this.replyExecutor = replyExecutor;
        this.ownsExecutors = ownsExecutors;
        java.util.Arrays.setAll(locks, ignored -> new Object());
    }

    @PreDestroy
    void closeExecutors() {
        if (!ownsExecutors) {
            return;
        }
        closeQuietly(noticeExecutor);
        closeQuietly(replyExecutor);
    }

    private static void closeQuietly(KeyedSerialExecutor executor) {
        if (executor instanceof AutoCloseable closeable) {
            try {
                closeable.close();
            } catch (Exception ex) {
                log.warn("关闭渠道串行队列失败，type={}", ex.getClass().getSimpleName());
            }
        }
    }

    public void receive(long channelId, ChannelConnection connection, ChannelMessage message) {
        synchronized (lock(channelId)) {
            if (!connections.current(channelId, connection)) {
                return;
            }
            ChannelEntity channel = channels.routing(channelId);
            if (channel == null || !Boolean.TRUE.equals(channel.getEnabled())) {
                return;
            }
            String key = channelId + ":" + message.chatType().name() + ":"
                    + (message.chatType() == ChannelChatType.DM ? message.senderId() : message.chatId());
            boolean ready = isAgentEnabled(channel.getAgentId());
            boolean unsupported = message.content() == null || message.content().isBlank();
            // Pending counts and claims already exclude expired rows. The scheduled sweep persists expiry.
            boolean full = !receiveOnly && !ready && inbox.countPendingSession(key) >= 10;
            String reason = receiveOnly ? "仅接收测试，未触发回复" : unsupported ? "仅支持文本消息" : full ? "PENDING_LIMIT_EXCEEDED"
                    : ready ? null : "未绑定可用 Agent";
            boolean ignored = receiveOnly || unsupported || full;
            String status = ignored ? "IGNORED" : "PENDING_AGENT";
            ChannelInboxEntity row = inbox.insert(new ChannelInboxEntity(null, channelId, message.messageId(), key, null,
                    message.chatType().name(), message.chatId(), message.senderId(), null,
                    unsupported ? "" : message.content(), status, null, null, reason, null,
                    ignored ? LocalDateTime.now(ZoneOffset.UTC) : null));
            if (row == null || receiveOnly) {
                return;
            }
            if (unsupported || full || !ready) {
                String notice = unsupported ? "当前暂仅支持文本消息"
                        : full ? "当前待处理消息已达上限（10 条），请等待管理员接入/恢复 Agent 后再试"
                        : "暂未接入可用 Agent，任务已登记排队，接入/恢复后自动处理";
                if (!noticeExecutor.submit(key, () -> sendNotice(connection, row, notice))) {
                    recordNotice(row, "提示队列已满，未发送");
                }
                return;
            }
            dispatch(row, channel.getAgentId(), connection);
        }
    }

    private void sendNotice(ChannelConnection connection, ChannelInboxEntity row, String notice) {
        ChannelInboxEntity current = inbox.findByExternalId(row.channelId(), row.externalMessageId());
        if (current == null || !row.status().equals(current.status())) {
            return;
        }
        if (!connections.current(row.channelId(), connection)) {
            recordNotice(row, "连接已更换，未发送提示");
            return;
        }
        try {
            connection.sendText(row.externalMessageId(), row.externalChatId(), notice);
        } catch (RuntimeException ex) {
            log.warn("渠道提示发送失败，channelId={}, type={}", row.channelId(), ex.getClass().getSimpleName());
            recordNotice(row, "文本提示发送失败");
            return;
        }
        recordNotice(row, "文本提示已发送");
        resolveName(row, connection);
    }

    private String resolveName(ChannelInboxEntity row, ChannelConnection connection) {
        if (row.senderName() != null && !row.senderName().isBlank()) {
            return row.senderName();
        }
        try {
            String name = connection.senderName(row.senderId());
            if (name != null && !name.isBlank()) {
                if (name.codePointCount(0, name.length()) > 64) {
                    name = name.substring(0, name.offsetByCodePoints(0, 64));
                }
                inbox.updateSenderName(row.channelId(), row.externalMessageId(), name);
                return name;
            }
        } catch (RuntimeException ex) {
            log.warn("获取渠道发言人失败，channelId={}, type={}", row.channelId(), ex.getClass().getSimpleName());
        }
        return null;
    }

    private void recordNotice(ChannelInboxEntity row, String outcome) {
        inbox.recordNotice(row.channelId(), row.externalMessageId(), row.status(), row.statusReason() + " · " + outcome);
    }

    public int replay(long channelId) {
        if (receiveOnly) {
            return 0;
        }
        synchronized (lock(channelId)) {
            ChannelEntity channel = requireChannel(channelId);
            inbox.expire(channelId);
            ChannelConnection connection = connections.connected(channelId);
            if (!Boolean.TRUE.equals(channel.getEnabled()) || !isAgentEnabled(channel.getAgentId())
                    || connection == null) {
                return 0;
            }
            int count = 0;
            long after = 0;
            while (connections.current(channelId, connection)) {
                var batch = inbox.pending(channelId, after, REPLAY_BATCH);
                for (ChannelInboxEntity row : batch) {
                    if (dispatch(row, channel.getAgentId(), connection)) count++;
                }
                if (batch.size() < REPLAY_BATCH) break;
                after = batch.getLast().id();
            }
            return count;
        }
    }

    public int ignore(long channelId) {
        synchronized (lock(channelId)) {
            requireChannel(channelId);
            inbox.expire(channelId);
            return inbox.ignorePending(channelId);
        }
    }

    private boolean isAgentEnabled(Long agentId) {
        if (agentId == null) {
            return false;
        }
        return agents.findSummary(agentId).map(AgentSummary::enabled).orElse(false);
    }

    @Scheduled(fixedDelay = 60000)
    public void expirePending() {
        inbox.expire(null);
    }

    private boolean dispatch(ChannelInboxEntity row, long agentId, ChannelConnection connection) {
        if (inbox.queue(row.id(), agentId) == 0) {
            return false;
        }
        // 准备和发送在渠道独立队列中串行处理，与会话调度队列物理隔离。
        if (!replyExecutor.submit(row.sessionKey(), () -> process(row, agentId, connection))) {
            inbox.finish(row.id(), "FAILED", "当前会话排队已满");
            return false;
        }
        return true;
    }

    private void process(ChannelInboxEntity row, long agentId, ChannelConnection connection) {
        if (!connections.current(row.channelId(), connection)) {
            inbox.finish(row.id(), "FAILED", "渠道连接已更换，未投递");
            return;
        }
        StreamingReplySink sink = null;
        String failure = null;
        // A DM placeholder needs no display name. The adapter rechecks ownership just before sending.
        BooleanSupplier current = () -> connections.current(row.channelId(), connection);
        try (var draft = connection.prepareReply(row.externalMessageId(), row.externalChatId())) {
            ChatType chatType = toSessionChatType(ChannelChatType.valueOf(row.chatType()));
            if (draft != null && chatType == ChatType.DM) sink = draft.publish(current);
            String senderName = resolveName(row, connection);
            if (!current.getAsBoolean()) {
                failure = "渠道连接已更换，未投递";
                return;
            }
            InboundMessage message = new InboundMessage.ChannelInbound(
                    row.channelId(),
                    agentId,
                    chatType,
                    row.externalChatId(),
                    row.senderId(),
                    senderName,
                    row.content(),
                    row.id()
            );
            if (sink == null) {
                sink = draft == null ? connection.reply(row.externalMessageId(), row.externalChatId()) : draft.publish(current);
            }
            ChannelEventBridge bridge = new ChannelEventBridge(sink, runId -> inbox.processing(row.id(), runId));
            DispatchHandle handle = dispatcher.dispatch(message, bridge);
            try {
                inbox.attachRun(row.id(), handle.runId());
            } catch (RuntimeException ex) {
                log.warn("关联渠道运行失败，inboxId={}, type={}", row.id(), ex.getClass().getSimpleName());
            }
            DispatchOutcome outcome = handle.completion().toCompletableFuture().join();
            if (!outcome.succeeded()) {
                failure = "运行未完成（" + outcome.statusCode() + "）";
            }
        } catch (RuntimeException ex) {
            failure = "任务投递或执行失败";
            log.warn("渠道任务失败，channelId={}, type={}", row.channelId(), ex.getClass().getSimpleName());
        } finally {
            boolean delivered = closeSink(sink, row.channelId());
            String detail = sink == null ? "未创建回复" : sink.deliverySummary();
            String reason = failure == null ? detail : failure + " · " + detail;
            inbox.finish(row.id(), failure == null && delivered ? "COMPLETED" : "FAILED", reason);
        }
    }

    private static ChatType toSessionChatType(ChannelChatType chatType) {
        return switch (chatType) {
            case DM -> ChatType.DM;
            case GROUP -> ChatType.GROUP;
        };
    }

    private boolean closeSink(StreamingReplySink sink, long channelId) {
        if (sink == null) {
            return false;
        }
        try {
            sink.close();
            return true;
        } catch (RuntimeException ex) {
            log.warn("渠道回复关闭失败，channelId={}, type={}", channelId, ex.getClass().getSimpleName());
            return false;
        }
    }

    private ChannelEntity requireChannel(long id) {
        ChannelEntity channel = channels.routing(id);
        if (channel == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "渠道不存在");
        }
        return channel;
    }

    private Object lock(long channelId) {
        return locks[Math.floorMod(channelId, locks.length)];
    }
}
