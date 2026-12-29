package com.agentfoundry.channel;

import com.agentfoundry.common.crypto.CryptoService;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class ChannelLifecycleManagerTest {
    private final ChannelAdapter adapter = mock(ChannelAdapter.class);
    private final ChannelMapper channels = mock(ChannelMapper.class);
    private final ChannelInboxService inbox = mock(ChannelInboxService.class);
    private final ChannelConnections connections = new ChannelConnections();
    private final CryptoService crypto = mock(CryptoService.class);
    private final ChannelEntity channel = new ChannelEntity();
    private final ChannelLifecycleManager lifecycle;

    ChannelLifecycleManagerTest() {
        channel.setId(1L);
        channel.setEnabled(true);
        channel.setType("FEISHU");
        channel.setConfigEncrypted("encrypted");
        when(crypto.decrypt("encrypted")).thenReturn("{}");
        when(channels.findById(1L)).thenReturn(channel);
        when(channels.findEnabled()).thenReturn(List.of(channel));
        when(adapter.type()).thenReturn("FEISHU");
        lifecycle = new ChannelLifecycleManager(List.of(adapter), channels, connections, inbox, crypto, new ObjectMapper());
    }

    @AfterEach
    void shutdown() {
        lifecycle.stop();
    }

    @Test
    void saturationWaitsForAdmissionAndDeliversOnceInOrder() throws Exception {
        var connection = mock(ChannelConnection.class);
        var callbacks = new LinkedBlockingQueue<Consumer<ChannelMessage>>();
        when(adapter.open(any())).thenReturn(connection);
        doAnswer(call -> {
            callbacks.add(call.getArgument(0));
            return null;
        }).when(connection).start(any(), any());
        var gate = new java.util.concurrent.CountDownLatch(1);
        var received = new LinkedBlockingQueue<String>();
        doAnswer(call -> {
            gate.await(5, TimeUnit.SECONDS);
            received.add(call.getArgument(2, ChannelMessage.class).messageId());
            return null;
        }).when(inbox).receive(eq(1L), same(connection), any());
        lifecycle.initialize();
        var send = callbacks.poll(2, TimeUnit.SECONDS);
        assertNotNull(send);
        int max = ChannelLifecycleManager.MAX_PENDING_CALLBACKS;
        var full = new java.util.concurrent.CountDownLatch(1);
        var producer = Thread.startVirtualThread(() -> {
            for (int i = 0; i <= max; i++) {
                if (i == max) full.countDown();
                send.accept(new ChannelMessage("m" + i, "chat", "user", ChannelChatType.DM, "hi"));
            }
        });
        try {
            assertTrue(full.await(2, TimeUnit.SECONDS));
            assertFalse(producer.join(java.time.Duration.ofMillis(100)));
        } finally {
            gate.countDown();
        }
        assertTrue(producer.join(java.time.Duration.ofSeconds(2)));
        for (int i = 0; i <= max; i++) assertEquals("m" + i, received.poll(2, TimeUnit.SECONDS));
        verify(inbox, times(max + 1)).receive(eq(1L), same(connection), any());
    }

    @Test
    void warmRestartRejectsLateCallbacksAndDisableTearsDownConnection() throws Exception {
        var original = mock(ChannelConnection.class);
        var replacement = mock(ChannelConnection.class);
        var callbacks = new LinkedBlockingQueue<Consumer<String>>();
        when(adapter.open(any())).thenReturn(original, replacement);
        for (var connection : List.of(original, replacement)) {
            doAnswer(call -> {
                callbacks.add(call.getArgument(1));
                return null;
            }).when(connection).start(any(), any());
        }

        lifecycle.initialize();
        var first = callbacks.poll(3, TimeUnit.SECONDS);
        assertNotNull(first);
        assertNull(connections.connected(1));
        first.accept("CONNECTED");
        verify(inbox, timeout(3000)).replay(1L);
        assertSame(original, connections.connected(1));

        lifecycle.changed(new ChannelChanged(1L, true));
        var second = callbacks.poll(3, TimeUnit.SECONDS);
        assertNotNull(second);
        verify(original).close();
        first.accept("CONNECTED");
        second.accept("CONNECTED");
        verify(inbox, timeout(3000).times(2)).replay(1L);
        assertSame(replacement, connections.connected(1));

        channel.setEnabled(false);
        lifecycle.changed(new ChannelChanged(1L, false));
        verify(channels, timeout(3000)).updateRuntime(1L, "STOPPED", null);
        verify(replacement).close();
        assertNull(connections.connected(1));
    }

    @Test
    void handshakeFailureClosesConnectionAndDoesNotPersistRawException() throws Exception {
        var connection = mock(ChannelConnection.class);
        when(adapter.open(any())).thenReturn(connection);
        doThrow(new IllegalStateException("private details")).when(connection).start(any(), any());
        lifecycle.initialize();
        verify(channels, timeout(3000)).updateRuntime(eq(1L), eq("ERROR"),
                argThat(message -> message != null && !message.contains("private details")));
        verify(connection).close();
        verifyNoInteractions(inbox);
        assertFalse(connections.hasConnection(1));
    }
}
