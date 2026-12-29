package com.agentfoundry.channel.feishu;

import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.util.List;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class FeishuCardReserveTest {
    @Test
    void sendsPrecreatedCardOnceAndRefillsOnlyAfterSuccessfulSend() throws Exception {
        var api = new RecordingApi();
        try (var reserve = new FeishuCardReserve(api)) {
            assertNull(reserve.claim());
            reserve.connected();
            reserve.connected();
            assertTrue(api.created.await(5, TimeUnit.SECONDS));
            try (var draft = FeishuStreamingCardSink.prepare(api, "message", "chat", reserve)) {
                var sink = draft.publish(() -> true);
                sink.onCompleted("done");
                sink.close();
            }
            assertTrue(api.refilled.await(5, TimeUnit.SECONDS));
        }
        assertEquals(List.of("card1"), List.copyOf(api.sent));
        assertEquals(List.of("card1:2", "card2:1"), List.copyOf(api.closed));
        assertEquals(2, api.creations.get());
    }

    @Test
    void aReplyClaimsAnInFlightCreationExactlyOnce() throws Exception {
        var api = new RecordingApi();
        try (var reserve = new FeishuCardReserve(api); var executor = Executors.newVirtualThreadPerTaskExecutor()) {
            reserve.connected();
            var start = new CountDownLatch(1);
            var first = executor.submit(() -> {
                await(start);
                return reserve.claim();
            });
            var second = executor.submit(() -> {
                await(start);
                return reserve.claim();
            });
            start.countDown();
            var left = first.get(5, TimeUnit.SECONDS);
            var right = second.get(5, TimeUnit.SECONDS);
            assertTrue((left == null) != (right == null));
            assertEquals("card1", (left == null ? right : left).get(5, TimeUnit.SECONDS));
            api.closeCard("card1", 1);
        }
        assertEquals(1, api.creations.get());
        assertEquals(List.of("card1:1"), List.copyOf(api.closed));
    }

    @Test
    void closeDuringCreationWaitsForCleanupAndRejectsLaterRefills() throws Exception {
        var release = new CountDownLatch(1);
        var api = new RecordingApi() {
            @Override
            public String createCard(String initialText) {
                String id = super.createCard(initialText);
                await(release);
                return id;
            }
        };
        var reserve = new FeishuCardReserve(api);
        try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
            reserve.connected();
            assertTrue(api.created.await(5, TimeUnit.SECONDS));
            var closing = executor.submit(reserve::close);
            reserve.disconnected();
            release.countDown();
            closing.get(5, TimeUnit.SECONDS);
            reserve.connected();
            reserve.refill();
            assertNull(reserve.claim());
        } finally {
            release.countDown();
            reserve.close();
        }
        assertEquals(1, api.creations.get());
        assertEquals(List.of("card1:1"), List.copyOf(api.closed));
    }

    @Test
    void abandonedDraftClosesWithoutSendingOrRefilling() {
        var api = new RecordingApi();
        try (var reserve = new FeishuCardReserve(api)) {
            reserve.connected();
            FeishuStreamingCardSink.prepare(api, "message", "chat", reserve).close();
        }
        assertEquals(1, api.creations.get());
        assertEquals(List.of("card1:1"), List.copyOf(api.closed));
        assertTrue(api.sent.isEmpty());
        assertTrue(api.texts.isEmpty());
    }

    @Test
    void expiredPlaceholderIsClosedWithoutIdleRefill() throws Exception {
        var api = new RecordingApi();
        try (var reserve = new FeishuCardReserve(api, Duration.ZERO)) {
            reserve.connected();
            assertTrue(api.retired.await(5, TimeUnit.SECONDS));
            assertNull(reserve.claim());
        }
        assertEquals(1, api.creations.get());
        assertEquals(List.of("card1:1"), List.copyOf(api.closed));
    }

    @Test
    void disconnectDuringCreationRetiresTheOldCardBeforeReconnecting() throws Exception {
        var release = new CountDownLatch(1);
        var api = new RecordingApi() {
            @Override
            public String createCard(String initialText) {
                String id = super.createCard(initialText);
                if ("card1".equals(id)) await(release);
                return id;
            }
        };
        try (var reserve = new FeishuCardReserve(api)) {
            reserve.connected();
            assertTrue(api.created.await(5, TimeUnit.SECONDS));
            reserve.disconnected();
            assertNull(reserve.claim());
            reserve.connected();
            assertEquals(1, api.creations.get());
            release.countDown();
            assertTrue(api.refilled.await(5, TimeUnit.SECONDS));
            assertEquals(List.of("card1:1"), List.copyOf(api.closed));
        } finally {
            release.countDown();
        }
        assertEquals(List.of("card1:1", "card2:1"), List.copyOf(api.closed));
        assertTrue(api.sent.isEmpty());
    }

    @Test
    void failedPrecreationUsesNormalCreationAndDoesNotBlockDelivery() {
        var api = new RecordingApi() {
            @Override
            public String createCard(String initialText) {
                String id = super.createCard(initialText);
                if ("card1".equals(id)) throw new FeishuApiException(123, false);
                return id;
            }
        };
        try (var reserve = new FeishuCardReserve(api)) {
            reserve.connected();
            var sink = new FeishuStreamingCardSink(api, "message", "chat", reserve);
            sink.onCompleted("done");
            sink.close();
            assertEquals(List.of("card2"), List.copyOf(api.sent));
            assertTrue(api.texts.isEmpty());
        }
        assertTrue(api.closed.contains("card2:2"));
    }

    @Test
    void uncertainSendClosesTheCardWithoutRetryOrRefill() {
        var api = new RecordingApi() {
            @Override
            public void sendCard(String messageId, String chatId, String cardId) {
                super.sendCard(messageId, chatId, cardId);
                throw new FeishuApiException(0, true);
            }
        };
        try (var reserve = new FeishuCardReserve(api)) {
            reserve.connected();
            var sink = new FeishuStreamingCardSink(api, "message", "chat", reserve);
            sink.onCompleted("done");
            assertThrows(IllegalStateException.class, sink::close);
        }
        assertEquals(1, api.creations.get());
        assertEquals(List.of("card1"), List.copyOf(api.sent));
        assertEquals(List.of("card1:1"), List.copyOf(api.closed));
        assertTrue(api.texts.isEmpty());
    }

    private static void await(CountDownLatch latch) {
        try {
            assertTrue(latch.await(5, TimeUnit.SECONDS));
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new AssertionError(ex);
        }
    }

    private static class RecordingApi implements FeishuCardApi {
        final AtomicInteger creations = new AtomicInteger();
        final CountDownLatch created = new CountDownLatch(1);
        final CountDownLatch refilled = new CountDownLatch(1);
        final CountDownLatch retired = new CountDownLatch(1);
        final ConcurrentLinkedQueue<String> sent = new ConcurrentLinkedQueue<>();
        final ConcurrentLinkedQueue<String> closed = new ConcurrentLinkedQueue<>();
        final ConcurrentLinkedQueue<String> texts = new ConcurrentLinkedQueue<>();

        @Override
        public String createCard(String initialText) {
            assertEquals(FeishuStreamingCardSink.INITIAL, initialText);
            int number = creations.incrementAndGet();
            if (number == 1) created.countDown();
            else refilled.countDown();
            return "card" + number;
        }

        @Override
        public void sendCard(String messageId, String chatId, String cardId) {
            sent.add(cardId);
        }

        @Override
        public void updateCard(String cardId, String text, int sequence) {
            assertFalse(text.isBlank());
        }

        @Override
        public void closeCard(String cardId, int sequence) {
            closed.add(cardId + ":" + sequence);
            retired.countDown();
        }

        @Override
        public void sendText(String messageId, String chatId, String text) {
            texts.add(text);
        }
    }
}
