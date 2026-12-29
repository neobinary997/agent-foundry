package com.agentfoundry.channel;

import com.agentfoundry.agent.AgentDirectory;
import com.agentfoundry.agent.AgentSummary;
import com.agentfoundry.common.concurrent.InMemoryKeyedSerialExecutor;
import com.agentfoundry.runtime.AgentEvent;
import com.agentfoundry.runtime.AgentEventListener;
import com.agentfoundry.session.ChatType;
import com.agentfoundry.session.DispatchHandle;
import com.agentfoundry.session.DispatchOutcome;
import com.agentfoundry.session.InboundMessage;
import com.agentfoundry.session.MessageDispatcher;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.mockito.ArgumentCaptor;

import java.util.List;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.inOrder;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.timeout;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

class ChannelInboxServiceTest {
    private final ChannelInboxMapper inbox = mock(ChannelInboxMapper.class);
    private final ChannelMapper channels = mock(ChannelMapper.class);
    private final AgentDirectory agents = mock(AgentDirectory.class);
    private final ChannelConnections connections = mock(ChannelConnections.class);
    private final ChannelConnection connection = mock(ChannelConnection.class);
    private final MessageDispatcher dispatcher = mock(MessageDispatcher.class);
    private final InMemoryKeyedSerialExecutor noticeExecutor = new InMemoryKeyedSerialExecutor();
    private final InMemoryKeyedSerialExecutor replyExecutor = new InMemoryKeyedSerialExecutor();
    private ChannelInboxService service;
    private ChannelEntity channel;

    @BeforeEach
    void setUp() {
        service = new ChannelInboxService(inbox, channels, agents, connections, dispatcher, noticeExecutor, replyExecutor, false);
        channel = new ChannelEntity();
        channel.setEnabled(true);
        when(channels.routing(1L)).thenReturn(channel);
        when(agents.findSummary(anyLong())).thenAnswer(call -> {
            long id = call.getArgument(0);
            return Optional.of(new AgentSummary(id, "Agent-" + id, Boolean.TRUE.equals(channel.getAgentEnabled())));
        });
        when(connections.current(1L, connection)).thenReturn(true);
        var inserted = new java.util.concurrent.ConcurrentHashMap<String, ChannelInboxEntity>();
        when(inbox.insert(any())).thenAnswer(call -> {
            ChannelInboxEntity row = call.getArgument(0);
            inserted.put(row.externalMessageId(), row);
            return row;
        });
        when(inbox.findByExternalId(eq(1L), anyString())).thenAnswer(call -> inserted.get(call.getArgument(1)));
    }

    @AfterEach
    void shutdown() {
        noticeExecutor.close();
        replyExecutor.close();
    }

    @Test
    void receiveOnlyPersistsWithoutDispatchOrReply() {
        channel.setAgentId(3L);
        channel.setAgentEnabled(true);
        var probe = new ChannelInboxService(inbox, channels, agents, connections, dispatcher, noticeExecutor, replyExecutor, true);
        probe.receive(1, connection, new ChannelMessage("m1", "chat", "user", ChannelChatType.DM, "hello"));
        verify(inbox).insert(argThat(row -> row.status().equals("IGNORED") && row.content().equals("hello")));
        assertEquals(0, probe.replay(1));
        verifyNoInteractions(connection, dispatcher);
    }

    @Test
    void slowNoticeDoesNotBlockOtherSessionsOrLetTheSameSessionOvertake() throws Exception {
        var slow = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        doAnswer(call -> {
            slow.countDown();
            release.await(5, TimeUnit.SECONDS);
            return null;
        }).when(connection).sendText(eq("one"), any(), any());
        var first = Thread.startVirtualThread(() -> service.receive(1, connection,
                new ChannelMessage("one", "chat", "a", ChannelChatType.DM, "hello")));
        try {
            assertTrue(slow.await(2, TimeUnit.SECONDS));
            first.join(500);
            assertTrue(!first.isAlive(), "接收线程不应等待飞书回复");
            service.receive(1, connection, new ChannelMessage("two", "chat", "a", ChannelChatType.DM, "again"));
            service.receive(1, connection, new ChannelMessage("three", "other", "b", ChannelChatType.DM, "hey"));
            verify(connection, timeout(1500)).sendText(eq("three"), any(), any());
            verify(connection, never()).sendText(eq("two"), any(), any());
        } finally {
            release.countDown();
        }
        verify(connection, timeout(1500)).sendText(eq("two"), any(), any());
    }

    @Test
    void firstDirectMessageResolvesSenderWithoutDelayingAnotherConversation() throws Exception {
        var release = new CountDownLatch(1);
        var lookup = new CountDownLatch(1);
        when(connection.senderName("a")).thenAnswer(call -> {
            lookup.countDown();
            release.await(4, TimeUnit.SECONDS);
            return "成员甲";
        });
        try {
            service.receive(1, connection, new ChannelMessage("first", "chat", "a", ChannelChatType.DM, "hello"));
            assertTrue(lookup.await(1500, TimeUnit.MILLISECONDS));
            service.receive(1, connection, new ChannelMessage("other", "group", "b", ChannelChatType.GROUP, "hello"));
            verify(connection, timeout(1000)).sendText(eq("other"), any(), any());
        } finally {
            release.countDown();
        }
        verify(inbox, timeout(1500)).recordNotice(eq(1L), eq("first"), eq("PENDING_AGENT"), contains("文本提示已发送"));
        verify(inbox, timeout(1500)).updateSenderName(1L, "first", "成员甲");
    }

    @Test
    void duplicateDoesNotSendAnotherNotice() {
        org.mockito.Mockito.doReturn(null).when(inbox).insert(any());
        service.receive(1, connection, new ChannelMessage("m1", "chat", "user", ChannelChatType.DM, "hello"));
        verify(connection, never()).sendText(any(), any(), any());
        verifyNoInteractions(dispatcher);
    }

    @Test
    void pendingLimitIgnoresAndNotifies() {
        when(inbox.countPendingSession("1:DM:user")).thenReturn(10L);
        service.receive(1, connection, new ChannelMessage("m1", "chat", "user", ChannelChatType.DM, "hello"));
        verify(inbox).insert(argThat(row -> row.status().equals("IGNORED")
                && row.statusReason().equals("PENDING_LIMIT_EXCEEDED")));
        verify(connection, timeout(2000)).sendText(eq("m1"), eq("chat"), contains("10"));
        verifyNoInteractions(dispatcher);
    }

    @Test
    void unsupportedMessageIsDeduplicatedBeforeNotice() {
        service.receive(1, connection, new ChannelMessage("m1", "chat", "user", ChannelChatType.DM, null));
        verify(inbox).insert(argThat(row -> row.status().equals("IGNORED")));
        verify(connection, timeout(2000)).sendText(eq("m1"), eq("chat"), contains("文本"));
    }

    @Test
    void ignoreExpiresBeforeIgnoringPendingMessages() {
        when(inbox.ignorePending(1L)).thenReturn(3);
        assertEquals(3, service.ignore(1));
        var order = inOrder(inbox);
        order.verify(inbox).expire(1L);
        order.verify(inbox).ignorePending(1L);
    }

    @Test
    void replayDoesNotQueueWithoutAvailableAgent() {
        assertEquals(0, service.replay(1));
        verify(inbox, never()).pending(anyLong(), anyLong(), org.mockito.ArgumentMatchers.anyInt());
        verifyNoInteractions(dispatcher);
    }

    @Test
    void replayMovesPastAnEntireBatchOfAlreadyClaimedRows() {
        channel.setAgentId(3L);
        channel.setAgentEnabled(true);
        when(connections.connected(1L)).thenReturn(connection);
        int size = ChannelInboxService.REPLAY_BATCH;
        var rows = java.util.stream.LongStream.rangeClosed(1, size + 1)
                .mapToObj(id -> new ChannelInboxEntity(id, 1L, "m" + id, "1:GROUP:g", null, "GROUP", "g",
                        "u", "成员", "hello", "PENDING_AGENT", null, null, null, null, null)).toList();
        when(inbox.pending(1L, 0, size)).thenReturn(rows.subList(0, size));
        when(inbox.pending(1L, size, size)).thenReturn(rows.subList(size, size + 1));
        assertEquals(0, service.replay(1));
        verify(inbox).queue(size + 1L, 3L);
    }

    @ParameterizedTest
    @ValueSource(booleans = {true, false})
    void replayClaimsPendingOnceAndChecksDeliveryAfterRun(boolean delivered) {
        channel.setAgentId(3L);
        channel.setAgentEnabled(true);
        var sink = mock(StreamingReplySink.class);
        String summary = delivered ? "流式卡片，引用回复，关流成功" : "发送失败，创建卡片失败，无需关流";
        when(sink.deliverySummary()).thenReturn(summary);
        if (!delivered) {
            doThrow(new IllegalStateException("delivery failed")).when(sink).close();
        }
        var row = new ChannelInboxEntity(10L, 1L, "m1", "1:GROUP:g", null, "GROUP", "g", "u", "成员",
                "hello", "PENDING_AGENT", null, null, null, null, null);
        when(connections.connected(1L)).thenReturn(connection);
        when(inbox.pending(1L, 0L, ChannelInboxService.REPLAY_BATCH)).thenReturn(List.of(row));
        when(inbox.queue(10L, 3L)).thenReturn(1, 0);
        when(connection.reply("m1", "g")).thenReturn(sink);
        var future = new CompletableFuture<DispatchOutcome>();
        when(dispatcher.dispatch(any(), any())).thenAnswer(call -> {
            AgentEventListener listener = call.getArgument(1);
            listener.onEvent(new AgentEvent.RunStarted(12L, 15L));
            return stubHandle(12L, 15L, "1:3:GROUP:g", future);
        });
        assertEquals(1, service.replay(1L));
        assertEquals(0, service.replay(1L));
        verify(dispatcher, timeout(2000)).dispatch(argThat(message ->
                message instanceof InboundMessage.ChannelInbound ch
                        && ch.channelId() == 1L
                        && ch.agentId() == 3L
                        && ch.chatType() == ChatType.GROUP
                        && ch.externalChatId().equals("g")
                        && ch.inboundMessageId() == 10L), any());
        verify(inbox, timeout(2000)).processing(10L, 12L);
        verify(sink, never()).close();
        future.complete(DispatchOutcome.completed(12L, "ok"));
        verify(sink, timeout(3000)).close();
        verify(inbox, timeout(3000)).finish(10L, delivered ? "COMPLETED" : "FAILED", summary);
    }

    @Test
    void queuedRunsKeepTheirAgentAndReplyOrderAcrossRebindingWhileOtherSessionsProceed() throws Exception {
        channel.setAgentId(3L);
        channel.setAgentEnabled(true);
        var first = new CompletableFuture<DispatchOutcome>();
        var done = DispatchOutcome.completed(12L, "ok");
        var started = new CountDownLatch(1);
        org.mockito.Mockito.doAnswer(call -> {
            String id = call.<ChannelInboxEntity>getArgument(0).externalMessageId();
            String user = id.equals("3") ? "b" : "a";
            return new ChannelInboxEntity(Long.valueOf(id), 1L, id, "1:DM:" + user, null, "DM", "chat", user, "成员",
                    "hello", "PENDING_AGENT", null, null, null, null, null);
        }).when(inbox).insert(any());
        when(inbox.queue(anyLong(), anyLong())).thenReturn(1);
        when(connection.reply(any(), any())).thenAnswer(call -> {
            var reply = mock(StreamingReplySink.class);
            when(reply.deliverySummary()).thenReturn("流式卡片，关流成功");
            return reply;
        });
        when(dispatcher.dispatch(any(), any())).thenAnswer(call -> {
            InboundMessage.ChannelInbound msg = call.getArgument(0);
            boolean blocking = msg.inboundMessageId() == 1;
            if (blocking) started.countDown();
            String key = InboundMessage.channelSessionKey(
                    msg.channelId(), msg.agentId(), msg.chatType(), msg.senderId(), msg.externalChatId());
            return stubHandle(12L, 15L, key, blocking ? first : CompletableFuture.completedFuture(done));
        });
        try {
            service.receive(1, connection, new ChannelMessage("1", "chat", "a", ChannelChatType.DM, "hello"));
            assertTrue(started.await(2, TimeUnit.SECONDS));
            channel.setAgentId(4L);
            service.receive(1, connection, new ChannelMessage("2", "chat", "a", ChannelChatType.DM, "again"));
            channel.setAgentId(3L);
            service.receive(1, connection, new ChannelMessage("3", "chat", "b", ChannelChatType.DM, "other"));
            service.receive(1, connection, new ChannelMessage("4", "chat", "a", ChannelChatType.DM, "back"));
            verify(inbox, timeout(2000)).finish(eq(3L), eq("COMPLETED"), anyString());
            verify(connection, never()).reply("2", "chat");
        } finally {
            first.complete(done);
        }
        verify(inbox, timeout(2000)).finish(eq(4L), eq("COMPLETED"), anyString());
        var order = inOrder(inbox);
        order.verify(inbox).finish(eq(1L), eq("COMPLETED"), anyString());
        order.verify(inbox).finish(eq(2L), eq("COMPLETED"), anyString());
        order.verify(inbox).finish(eq(4L), eq("COMPLETED"), anyString());
        var received = ArgumentCaptor.forClass(InboundMessage.class);
        verify(dispatcher, times(4)).dispatch(received.capture(), any());
        assertEquals(List.of("1:3:DM:a", "1:3:DM:b", "1:4:DM:a", "1:3:DM:a"),
                received.getAllValues().stream()
                        .map(msg -> (InboundMessage.ChannelInbound) msg)
                        .map(ch -> InboundMessage.channelSessionKey(
                                ch.channelId(), ch.agentId(), ch.chatType(), ch.senderId(), ch.externalChatId()))
                        .toList());
        assertEquals(4L, received.getAllValues().get(2).agentId());
        verify(inbox).queue(2L, 4L);
    }

    @Test
    void blockedNoticeDoesNotReplyAfterPendingMessageIsIgnored() throws Exception {
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var drained = new CountDownLatch(1);
        var ignored = new java.util.concurrent.atomic.AtomicBoolean();
        when(inbox.findByExternalId(1L, "one")).thenReturn(noticeRow("one", "PENDING_AGENT"));
        when(inbox.findByExternalId(1L, "two")).thenAnswer(call ->
                noticeRow("two", ignored.get() ? "IGNORED" : "PENDING_AGENT"));
        when(inbox.ignorePending(1L)).thenAnswer(call -> {
            ignored.set(true);
            return 2;
        });
        doAnswer(call -> {
            entered.countDown();
            release.await(5, TimeUnit.SECONDS);
            return null;
        }).when(connection).sendText(eq("one"), any(), any());
        try {
            service.receive(1, connection, new ChannelMessage("one", "chat", "a", ChannelChatType.DM, "hello"));
            assertTrue(entered.await(2, TimeUnit.SECONDS));
            service.receive(1, connection, new ChannelMessage("two", "chat", "a", ChannelChatType.DM, "again"));
            assertEquals(2, service.ignore(1));
            assertTrue(noticeExecutor.submit("1:DM:a", drained::countDown));
        } finally {
            release.countDown();
        }
        assertTrue(drained.await(2, TimeUnit.SECONDS));
        verify(connection, never()).sendText(eq("two"), any(), any());
    }

    private static ChannelInboxEntity noticeRow(String id, String status) {
        return new ChannelInboxEntity(1L, 1L, id, "1:DM:a", null, "DM", "chat", "a", null,
                "hello", status, null, null, "未绑定可用 Agent", null, null);
    }

    @Test
    void directMessageReleasesDraftBeforeLookupButNeverDispatchesAfterReplacement() throws Exception {
        channel.setAgentId(3L);
        channel.setAgentEnabled(true);
        org.mockito.Mockito.doReturn(noticeRow("m1", "PENDING_AGENT")).when(inbox).insert(any());
        when(inbox.queue(1L, 3L)).thenReturn(1);
        var draft = mock(ChannelConnection.Draft.class);
        var sink = mock(StreamingReplySink.class);
        when(connection.prepareReply("m1", "chat")).thenReturn(draft);
        when(draft.publish(any())).thenReturn(sink);
        var lookup = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        when(connection.senderName("a")).thenAnswer(call -> {
            lookup.countDown();
            release.await(5, TimeUnit.SECONDS);
            return "成员";
        });
        try {
            service.receive(1, connection, new ChannelMessage("m1", "chat", "a", ChannelChatType.DM, "hello"));
            assertTrue(lookup.await(2, TimeUnit.SECONDS));
            verify(draft).publish(any());
            when(connections.current(1L, connection)).thenReturn(false);
        } finally {
            release.countDown();
        }
        verify(sink, timeout(2000)).close();
        verifyNoInteractions(dispatcher);
    }

    @Test
    void replacementDuringSenderLookupDoesNotDispatchToOldConnection() throws Exception {
        channel.setAgentId(3L);
        channel.setAgentEnabled(true);
        var row = new ChannelInboxEntity(10L, 1L, "m1", "1:GROUP:g", null, "GROUP", "g", "u", null,
                "hello", "PENDING_AGENT", null, null, null, null, null);
        when(connections.connected(1L)).thenReturn(connection);
        when(inbox.pending(1L, 0L, ChannelInboxService.REPLAY_BATCH)).thenReturn(List.of(row));
        when(inbox.queue(10L, 3L)).thenReturn(1);
        var lookup = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        when(connection.senderName("u")).thenAnswer(call -> {
            lookup.countDown();
            release.await(5, TimeUnit.SECONDS);
            return "成员";
        });
        try {
            assertEquals(1, service.replay(1));
            assertTrue(lookup.await(2, TimeUnit.SECONDS));
            when(connections.current(1L, connection)).thenReturn(false);
        } finally {
            release.countDown();
        }
        verify(inbox, timeout(2000)).finish(eq(10L), eq("FAILED"), anyString());
        verifyNoInteractions(dispatcher);
        verify(connection, never()).reply(any(), any());
    }

    @Test
    void staleConnectionDoesNotInsert() {
        when(connections.current(1L, connection)).thenReturn(false);
        service.receive(1, connection, new ChannelMessage("m1", "chat", "user", ChannelChatType.DM, "hello"));
        verifyNoInteractions(inbox, dispatcher);
    }

    private static DispatchHandle stubHandle(
            long runId,
            long sessionId,
            String sessionKey,
            CompletableFuture<DispatchOutcome> future
    ) {
        return new DispatchHandle() {
            @Override
            public long runId() {
                return runId;
            }

            @Override
            public long sessionId() {
                return sessionId;
            }

            @Override
            public String sessionKey() {
                return sessionKey;
            }

            @Override
            public void cancel() {
                future.cancel(false);
            }

            @Override
            public CompletionStage<DispatchOutcome> completion() {
                return future;
            }
        };
    }
}
