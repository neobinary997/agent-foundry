package com.agentfoundry.channel.feishu;

import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class FeishuStreamingCardSinkTest {
    @Test
    void abandonedDraftClosesWithoutSendingOrFallingBack() {
        var api = new RecordingApi();
        FeishuStreamingCardSink.prepare(api, "message", "chat", null).close();
        assertEquals(List.of("create", "close"), api.calls);
        var unavailable = new RecordingApi() {
            @Override
            public String createCard(String initialText) {
                throw new IllegalStateException("unavailable");
            }
        };
        FeishuStreamingCardSink.prepare(unavailable, "message", "chat", null).close();
        assertTrue(unavailable.calls.isEmpty());
    }

    @Test
    void replacedConnectionClosesDraftWithoutCardOrTextSend() {
        var api = new RecordingApi();
        try (var draft = FeishuStreamingCardSink.prepare(api, "message", "chat", null)) {
            var sink = draft.publish(() -> false);
            sink.onCompleted("done");
            assertThrows(IllegalStateException.class, sink::close);
        }
        assertEquals(List.of("create", "close"), api.calls);
    }

    @Test
    void replacementAfterSendingOnlyClosesTheCard() {
        var current = new java.util.concurrent.atomic.AtomicBoolean(true);
        var api = new RecordingApi() {
            @Override
            public void sendCard(String messageId, String chatId, String cardId) {
                super.sendCard(messageId, chatId, cardId);
                current.set(false);
            }
        };
        try (var draft = FeishuStreamingCardSink.prepare(api, "message", "chat", null)) {
            var sink = draft.publish(current::get);
            sink.onCompleted("done");
            assertThrows(IllegalStateException.class, sink::close);
            assertTrue(sink.deliverySummary().contains("停止更新"));
        }
        assertEquals(List.of("create", "send", "close"), api.calls);
    }

    @Test
    void replacementAfterCardRejectionSuppressesTextFallback() {
        var current = new java.util.concurrent.atomic.AtomicBoolean(true);
        var api = new RecordingApi() {
            @Override
            public void sendCard(String messageId, String chatId, String cardId) {
                current.set(false);
                throw new IllegalStateException("rejected");
            }
        };
        try (var draft = FeishuStreamingCardSink.prepare(api, "message", "chat", null)) {
            var sink = draft.publish(current::get);
            sink.onCompleted("done");
            assertThrows(IllegalStateException.class, sink::close);
        }
        assertEquals(List.of("create", "close"), api.calls);
    }

    @Test
    void draftIsPublishedOnlyOnceAndClosedByTheSink() {
        var api = new RecordingApi();
        try (var draft = FeishuStreamingCardSink.prepare(api, "message", "chat", null)) {
            var sink = draft.publish(() -> true);
            assertThrows(IllegalStateException.class, () -> draft.publish(() -> true));
            sink.onCompleted("done");
            sink.close();
        }
        assertEquals(List.of("create", "send", "update:done", "close"), api.calls);
    }

    @Test
    void skipsRepeatedTerminalUpdateAfterSuccessfulBodyUpdate() throws Exception {
        var api = new ObservedUpdateApi();
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onTextDelta("done");
        try {
            assertTrue(api.updated.await(5, TimeUnit.SECONDS));
            sink.onCompleted("done");
        } finally {
            sink.close();
        }
        assertEquals(List.of("create", "send", "update:done", "close"), api.calls);
        assertTrue(sink.deliverySummary().contains("更新 1 次"));
    }

    @Test
    void deliversChangedTerminalBodyAfterPartialUpdate() throws Exception {
        var api = new ObservedUpdateApi();
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onTextDelta("partial");
        try {
            assertTrue(api.updated.await(5, TimeUnit.SECONDS));
            sink.onCompleted("complete");
        } finally {
            sink.close();
        }
        assertEquals(List.of("create", "send", "update:partial", "update:complete", "close"), api.calls);
    }

    @Test
    void sendsFinalTextAndClosesOnlyOnce() {
        var api = new RecordingApi();
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onToolProgress("tool");
        sink.onTextDelta("partial");
        sink.onCompleted("final answer");
        sink.close();
        sink.close();
        assertEquals("create", api.calls.getFirst());
        assertEquals("send", api.calls.get(1));
        assertEquals(List.of("update:final answer", "close"), api.calls.subList(api.calls.size() - 2, api.calls.size()));
        assertEquals(1, api.calls.stream().filter("close"::equals).count());
    }

    @Test
    void fallsBackToTextWhenCardCreationFails() {
        var api = new RecordingApi() {
            @Override
            public String createCard(String initialText) {
                throw new IllegalStateException("unavailable");
            }
        };
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onCompleted("answer");
        sink.close();
        sink.close();
        assertEquals(List.of("text:answer"), api.calls);
    }

    @Test
    void closesWithoutTerminalEventUsingAccumulatedText() {
        var api = new RecordingApi();
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onTextDelta("partial");
        sink.close();
        assertTrue(api.calls.contains("update:partial"));
        assertEquals("close", api.calls.getLast());
    }

    @Test
    void closesCardAndSendsTextWhenUpdateFails() {
        var api = new RecordingApi() {
            @Override
            public void updateCard(String cardId, String text, int sequence) {
                throw new IllegalStateException("unavailable");
            }
        };
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onCompleted("answer");
        sink.close();
        assertEquals(List.of("create", "send", "close", "text:answer"), api.calls);
    }

    @Test
    void presentsSafeFailureMessage() {
        var api = new RecordingApi();
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onFailed("任务处理超时，请稍后重试。");
        sink.close();
        assertTrue(api.calls.contains("update:任务处理超时，请稍后重试。"));
    }

    @Test
    void reportsFailureWhenBothDeliveryMethodsFail() {
        var api = new RecordingApi() {
            @Override
            public String createCard(String initialText) {
                throw new IllegalStateException("raw secret");
            }

            @Override
            public void sendText(String messageId, String chatId, String text) {
                throw new IllegalStateException("raw secret");
            }
        };
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onCompleted("answer");
        assertEquals("飞书回复发送失败", assertThrows(IllegalStateException.class, sink::close).getMessage());
    }

    @Test
    void showsSafeToolNameEvenWhenToolFinishesImmediately() {
        var api = new RecordingApi();
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onToolProgress("dbx_list_tables");
        sink.onTextDelta("answer");
        sink.onCompleted("answer");
        sink.close();
        assertTrue(api.calls.stream().anyMatch(call -> call.contains("dbx_list_tables")));
        assertTrue(sink.deliverySummary().contains("流式卡片"));
        assertTrue(sink.deliverySummary().contains("工具进度 1 次"));
        assertTrue(sink.deliverySummary().contains("关流成功"));
    }

    @Test
    void fallsBackToGenericToolProgressWhenNameIsBlankOrUnsafe() {
        var api = new RecordingApi();
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onToolProgress("bad / name");
        sink.onCompleted("answer");
        sink.close();
        assertTrue(api.calls.stream().anyMatch(call -> call.contains("🔧 正在调用工具…")));
        assertFalse(api.calls.toString().contains("bad / name"));
    }

    @Test
    void summarizesFallbackAndFailedDelivery() {
        var api = new RecordingApi() {
            @Override
            public String createCard(String initialText) {
                throw new FeishuApiException(123, false);
            }

            @Override
            public void sendText(String messageId, String chatId, String text) {
                throw new IllegalStateException("private");
            }
        };
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onCompleted("answer");
        assertThrows(IllegalStateException.class, sink::close);
        assertTrue(sink.deliverySummary().contains("发送失败"));
        assertTrue(sink.deliverySummary().contains("123"));
        assertFalse(sink.deliverySummary().contains("private"));
    }

    @Test
    void doesNotDuplicateAnUncertainCardSend() {
        var api = new RecordingApi() {
            @Override
            public void sendCard(String messageId, String chatId, String cardId) {
                throw new FeishuApiException(0, true);
            }
        };
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onCompleted("answer");
        assertThrows(IllegalStateException.class, sink::close);
        assertEquals(List.of("create", "close"), api.calls);
        assertTrue(sink.deliverySummary().contains("未重复发送"));
    }

    @Test
    void summarizesCloseFailureWithoutRawException() {
        var api = new RecordingApi() {
            @Override
            public void closeCard(String cardId, int sequence) {
                throw new FeishuApiException(456, false);
            }
        };
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onCompleted("answer");
        sink.close();
        assertTrue(sink.deliverySummary().contains("关流失败"));
        assertTrue(sink.deliverySummary().contains("456"));
    }

    private static final class ObservedUpdateApi extends RecordingApi {
        final CountDownLatch updated = new CountDownLatch(1);

        @Override
        public void updateCard(String cardId, String text, int sequence) {
            super.updateCard(cardId, text, sequence);
            updated.countDown();
        }
    }

    private static class RecordingApi implements FeishuCardApi {
        final List<String> calls = new ArrayList<>();

        public String createCard(String initialText) {
            calls.add("create");
            return "card";
        }

        public void sendCard(String messageId, String chatId, String cardId) {
            calls.add("send");
        }

        public void updateCard(String cardId, String text, int sequence) {
            calls.add("update:" + text);
        }

        public void closeCard(String cardId, int sequence) {
            calls.add("close");
        }

        public void sendText(String messageId, String chatId, String text) {
            calls.add("text:" + text);
        }
    }
}
