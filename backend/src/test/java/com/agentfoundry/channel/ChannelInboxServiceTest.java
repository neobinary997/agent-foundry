package com.agentfoundry.channel;

import com.agentfoundry.persistence.entity.ChannelEntity;
import com.agentfoundry.persistence.mapper.ChannelInboxMapper;
import com.agentfoundry.persistence.mapper.ChannelMapper;
import com.agentfoundry.session.ChatType;
import com.agentfoundry.session.InboundMessage;
import com.agentfoundry.session.SessionDispatcher;
import com.agentfoundry.session.SessionSerialExecutor;
import org.junit.jupiter.api.AfterEach;
import com.agentfoundry.session.SessionExecutionHandle;
import com.agentfoundry.admin.dto.InboxView;
import com.agentfoundry.runtime.AgentEvent;
import com.agentfoundry.runtime.AgentEventListener;
import com.agentfoundry.runtime.AgentRunResult;
import com.agentfoundry.runtime.AgentRunStatus;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import static org.junit.jupiter.api.Assertions.assertTrue;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.mockito.ArgumentCaptor;
import org.springframework.dao.DuplicateKeyException;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class ChannelInboxServiceTest {
    private final ChannelInboxMapper inbox = mock(ChannelInboxMapper.class);
    private final ChannelMapper channels = mock(ChannelMapper.class);
    private final ChannelConnections connections = mock(ChannelConnections.class);
    private final ChannelConnection connection = mock(ChannelConnection.class);
    private final SessionDispatcher dispatcher = mock(SessionDispatcher.class);
    private final SessionSerialExecutor sessions = new SessionSerialExecutor();
    private ChannelInboxService service;
    private ChannelEntity channel;

    @BeforeEach
    void setUp() {
        service = new ChannelInboxService(inbox, channels, connections, dispatcher, sessions, false);
        channel = new ChannelEntity();
        channel.setEnabled(true);
        when(channels.findById(1L)).thenReturn(channel);
        when(connections.current(1L, connection)).thenReturn(true);
        var inserted = new java.util.concurrent.ConcurrentHashMap<String, InboxView>();
        when(inbox.insert(any())).thenAnswer(call -> {
            InboxView row = call.getArgument(0);
            inserted.put(row.externalMessageId(), row);
            return 1;
        });
        when(inbox.findByExternalId(eq(1L), anyString())).thenAnswer(call -> inserted.get(call.getArgument(1)));
    }

    @AfterEach
    void shutdown() {
        sessions.destroy();
    }

    @Test
    void receiveOnlyPersistsWithoutDispatchOrReply() {
        channel.setAgentId(3L);
        channel.setAgentEnabled(true);
        var probe = new ChannelInboxService(inbox, channels, connections, dispatcher, sessions, true);
        probe.receive(1, connection, new ChannelMessage("m1", "chat", "user", ChatType.DM, "hello"));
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
                new ChannelMessage("one", "chat", "a", ChatType.DM, "hello")));
        try {
            assertTrue(slow.await(2, TimeUnit.SECONDS));
            first.join(500);
            assertTrue(!first.isAlive(), "接收线程不应等待飞书回复");
            service.receive(1, connection, new ChannelMessage("two", "chat", "a", ChatType.DM, "again"));
            service.receive(1, connection, new ChannelMessage("three", "other", "b", ChatType.DM, "hey"));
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
            service.receive(1, connection, new ChannelMessage("first", "chat", "a", ChatType.DM, "hello"));
            assertTrue(lookup.await(1500, TimeUnit.MILLISECONDS));
            service.receive(1, connection, new ChannelMessage("other", "group", "b", ChatType.GROUP, "hello"));
            verify(connection, timeout(1000)).sendText(eq("other"), any(), any());
        } finally {
            release.countDown();
        }
        verify(inbox, timeout(1500)).recordNotice(eq(1L), eq("first"), eq("PENDING_AGENT"), contains("文本提示已发送"));
        verify(inbox, timeout(1500)).updateSenderName(1L, "first", "成员甲");
    }

    @Test
    void duplicateDoesNotSendAnotherNotice() {
        doThrow(new DuplicateKeyException("duplicate")).when(inbox).insert(any());
        service.receive(1, connection, new ChannelMessage("m1", "chat", "user", ChatType.DM, "hello"));
        verify(connection, never()).sendText(any(), any(), any());
        verifyNoInteractions(dispatcher);
    }

    @Test
    void pendingLimitIgnoresAndNotifies() {
        when(inbox.countPendingSession("1:DM:user")).thenReturn(10L);
        service.receive(1, connection, new ChannelMessage("m1", "chat", "user", ChatType.DM, "hello"));
        verify(inbox).insert(argThat(row -> row.status().equals("IGNORED")
                && row.statusReason().equals("PENDING_LIMIT_EXCEEDED")));
        verify(connection, timeout(2000)).sendText(eq("m1"), eq("chat"), contains("10"));
        verifyNoInteractions(dispatcher);
    }

    @Test
    void unsupportedMessageIsDeduplicatedBeforeNotice() {
        service.receive(1, connection, new ChannelMessage("m1", "chat", "user", ChatType.DM, null));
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
        verify(inbox, never()).pending(anyLong());
        verifyNoInteractions(dispatcher);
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
        var row = new InboxView(10L, 1L, "m1", "1:GROUP:g", null, "GROUP", "g", "u", "成员",
                "hello", "PENDING_AGENT", null, null, null, null, null);
        when(connections.connected(1L)).thenReturn(connection);
        when(inbox.pending(1L)).thenReturn(List.of(row));
        when(inbox.queue(10L, 3L)).thenReturn(1, 0);
        when(connection.reply("m1", "g")).thenReturn(sink);
        var future = new CompletableFuture<AgentRunResult>();
        when(dispatcher.dispatch(any(), any(), isNull())).thenAnswer(call -> {
            AgentEventListener listener = call.getArgument(1);
            listener.onEvent(new AgentEvent.RunStarted(12L, 15L));
            return new SessionExecutionHandle(12L, 15L, call.<InboundMessage>getArgument(0).sessionKey(), null, future);
        });
        assertEquals(1, service.replay(1L));
        assertEquals(0, service.replay(1L));
        verify(dispatcher, timeout(2000)).dispatch(argThat(message -> message.sessionKey().equals("1:3:GROUP:g")
                && message.inboundMessageId() == 10L && message.agentId() == 3L), any(), isNull());
        verify(inbox, timeout(2000)).processing(10L, 12L);
        verify(sink, never()).close();
        future.complete(new AgentRunResult(12L, AgentRunStatus.COMPLETED, "ok", 1, 0, 1, 1, null, 15));
        verify(sink, timeout(3000)).close();
        verify(inbox, timeout(3000)).finish(10L, delivered ? "COMPLETED" : "FAILED", summary);
    }

    @Test
    void queuedRunsKeepTheirAgentAndReplyOrderAcrossRebindingWhileOtherSessionsProceed() throws Exception {
        channel.setAgentId(3L);
        channel.setAgentEnabled(true);
        var first = new CompletableFuture<AgentRunResult>();
        var done = new AgentRunResult(12, AgentRunStatus.COMPLETED, "ok", 1, 0, 0, 0, null, 1);
        var started = new CountDownLatch(1);
        when(inbox.findByExternalId(eq(1L), anyString())).thenAnswer(call -> {
            String id = call.getArgument(1);
            String user = id.equals("3") ? "b" : "a";
            return new InboxView(Long.valueOf(id), 1L, id, "1:DM:" + user, null, "DM", "chat", user, "成员",
                    "hello", "PENDING_AGENT", null, null, null, null, null);
        });
        when(inbox.queue(anyLong(), anyLong())).thenReturn(1);
        when(connection.reply(any(), any())).thenAnswer(call -> {
            var reply = mock(StreamingReplySink.class);
            when(reply.deliverySummary()).thenReturn("流式卡片，关流成功");
            return reply;
        });
        when(dispatcher.dispatch(any(), any(), isNull())).thenAnswer(call -> {
            InboundMessage msg = call.getArgument(0);
            boolean blocking = msg.inboundMessageId() == 1;
            if (blocking) started.countDown();
            return new SessionExecutionHandle(12L, 15L, msg.sessionKey(), null,
                    blocking ? first : CompletableFuture.completedFuture(done));
        });
        try {
            service.receive(1, connection, new ChannelMessage("1", "chat", "a", ChatType.DM, "hello"));
            assertTrue(started.await(2, TimeUnit.SECONDS));
            channel.setAgentId(4L);
            service.receive(1, connection, new ChannelMessage("2", "chat", "a", ChatType.DM, "again"));
            channel.setAgentId(3L);
            service.receive(1, connection, new ChannelMessage("3", "chat", "b", ChatType.DM, "other"));
            service.receive(1, connection, new ChannelMessage("4", "chat", "a", ChatType.DM, "back"));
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
        verify(dispatcher, times(4)).dispatch(received.capture(), any(), isNull());
        assertEquals(List.of("1:3:DM:a", "1:3:DM:b", "1:4:DM:a", "1:3:DM:a"),
                received.getAllValues().stream().map(InboundMessage::sessionKey).toList());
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
            service.receive(1, connection, new ChannelMessage("one", "chat", "a", ChatType.DM, "hello"));
            assertTrue(entered.await(2, TimeUnit.SECONDS));
            service.receive(1, connection, new ChannelMessage("two", "chat", "a", ChatType.DM, "again"));
            assertEquals(2, service.ignore(1));
            assertTrue(sessions.submit("notice:1:DM:a", drained::countDown));
        } finally {
            release.countDown();
        }
        assertTrue(drained.await(2, TimeUnit.SECONDS));
        verify(connection, never()).sendText(eq("two"), any(), any());
    }

    private static InboxView noticeRow(String id, String status) {
        return new InboxView(1L, 1L, id, "1:DM:a", null, "DM", "chat", "a", null,
                "hello", status, null, null, "未绑定可用 Agent", null, null);
    }

    @Test
    void replacementDuringSenderLookupDoesNotDispatchToOldConnection() throws Exception {
        channel.setAgentId(3L);
        channel.setAgentEnabled(true);
        var row = new InboxView(10L, 1L, "m1", "1:GROUP:g", null, "GROUP", "g", "u", null,
                "hello", "PENDING_AGENT", null, null, null, null, null);
        when(connections.connected(1L)).thenReturn(connection);
        when(inbox.pending(1L)).thenReturn(List.of(row));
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
        service.receive(1, connection, new ChannelMessage("m1", "chat", "user", ChatType.DM, "hello"));
        verifyNoInteractions(inbox, dispatcher);
    }
}
