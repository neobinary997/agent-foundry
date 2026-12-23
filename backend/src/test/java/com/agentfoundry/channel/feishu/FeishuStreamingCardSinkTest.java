package com.agentfoundry.channel.feishu;

import com.agentfoundry.runtime.AgentEvent;
import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.assertThrows;

class FeishuStreamingCardSinkTest {
    @Test
    void sendsFinalTextAndClosesOnlyOnce() {
        var api = new RecordingApi();
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onEvent(new AgentEvent.ReasoningDelta("private reasoning"));
        sink.onEvent(new AgentEvent.ToolCallStarted("id", "tool", "secret"));
        sink.onEvent(new AgentEvent.TextDelta("partial"));
        sink.onEvent(new AgentEvent.RunCompleted(1, "final answer", 1, 0, 0));
        sink.close();
        sink.close();
        assertEquals("create", api.calls.getFirst());
        assertEquals("send", api.calls.get(1));
        assertEquals(List.of("update:final answer", "close"), api.calls.subList(api.calls.size() - 2, api.calls.size()));
        assertFalse(api.calls.toString().contains("private reasoning"));
        assertFalse(api.calls.toString().contains("secret"));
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
        sink.onEvent(new AgentEvent.RunCompleted(1, "answer", 1, 0, 0));
        sink.close();
        sink.close();
        assertEquals(List.of("text:answer"), api.calls);
    }

    @Test
    void closesWithoutTerminalEventUsingAccumulatedText() {
        var api = new RecordingApi();
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onEvent(new AgentEvent.TextDelta("partial"));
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
        sink.onEvent(new AgentEvent.RunCompleted(1, "answer", 1, 0, 0));
        sink.close();
        assertEquals(List.of("create", "send", "close", "text:answer"), api.calls);
    }

    @Test
    void presentsSafeFailureMessage() {
        var api = new RecordingApi();
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onEvent(new AgentEvent.RunFailed(1, "TIMEOUT", "raw secret"));
        sink.close();
        assertTrue(api.calls.contains("update:任务处理超时，请稍后重试。"));
        assertFalse(api.calls.toString().contains("raw secret"));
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
        sink.onEvent(new AgentEvent.RunCompleted(1, "answer", 1, 0, 0));
        assertEquals("飞书回复发送失败", assertThrows(IllegalStateException.class, sink::close).getMessage());
    }

    @Test
    void showsSafeToolNameEvenWhenToolFinishesImmediately() {
        var api = new RecordingApi();
        var sink = new FeishuStreamingCardSink(api, "message", "chat");
        sink.onEvent(new AgentEvent.ToolCallStarted("id", "DBX Desktop / dbx_list_tables", "secret"));
        sink.onEvent(new AgentEvent.ToolCallFinished("id", "DBX Desktop / dbx_list_tables", false, 1, "private"));
        sink.onEvent(new AgentEvent.TextDelta("answer"));
        sink.onEvent(new AgentEvent.RunCompleted(1, "answer", 1, 0, 0));
        sink.close();
        assertTrue(api.calls.stream().anyMatch(call -> call.contains("dbx_list_tables")));
        assertFalse(api.calls.toString().contains("secret"));
        assertFalse(api.calls.toString().contains("private"));
        assertTrue(sink.deliverySummary().contains("流式卡片"));
        assertTrue(sink.deliverySummary().contains("工具进度 1 次"));
        assertTrue(sink.deliverySummary().contains("关流成功"));
        assertFalse(sink.deliverySummary().contains("secret"));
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
        sink.onEvent(new AgentEvent.RunCompleted(1, "answer", 1, 0, 0));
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
        sink.onEvent(new AgentEvent.RunCompleted(1, "answer", 1, 0, 0));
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
        sink.onEvent(new AgentEvent.RunCompleted(1, "answer", 1, 0, 0));
        sink.close();
        assertTrue(sink.deliverySummary().contains("关流失败"));
        assertTrue(sink.deliverySummary().contains("456"));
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
