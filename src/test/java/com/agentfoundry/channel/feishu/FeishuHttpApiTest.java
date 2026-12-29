package com.agentfoundry.channel.feishu;

import com.agentfoundry.channel.ChannelCredentials;
import okhttp3.OkHttpClient;
import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class FeishuHttpApiTest {
    private final ObjectMapper json = new ObjectMapper();

    @Test
    void createsUpdatesAndClosesCardWithCachedToken() throws Exception {
        try (var server = new MockWebServer()) {
            server.start();
            enqueue(server, "{\"code\":0,\"tenant_access_token\":\"test-token\",\"expire\":7200}");
            enqueue(server, "{\"code\":0,\"data\":{\"card_id\":\"card\"}}");
            enqueue(server, "{\"code\":0}");
            enqueue(server, "{\"code\":0}");
            enqueue(server, "{\"code\":0}");
            var api = api(server);
            assertEquals("card", api.createCard("initial"));
            api.sendCard("message", "chat", "card");
            api.updateCard("card", "answer", 1);
            api.closeCard("card", 2);

            var auth = server.takeRequest();
            assertEquals("/open-apis/auth/v3/tenant_access_token/internal", auth.getPath());
            assertEquals(null, auth.getHeader("Authorization"));
            var create = server.takeRequest();
            assertEquals("Bearer test-token", create.getHeader("Authorization"));
            var card = json.readTree(json.readTree(create.getBody().readUtf8()).path("data").asText());
            assertTrue(card.path("config").path("streaming_mode").asBoolean());
            assertEquals("main_md", card.path("body").path("elements").get(0).path("element_id").asText());
            assertEquals("/open-apis/im/v1/messages/message/reply", server.takeRequest().getPath());
            var update = server.takeRequest();
            assertEquals("PUT", update.getMethod());
            assertEquals("/open-apis/cardkit/v1/cards/card/elements/main_md/content", update.getPath());
            assertEquals(1, json.readTree(update.getBody().readUtf8()).path("sequence").asInt());
            var close = server.takeRequest();
            assertEquals("PATCH", close.getMethod());
            var settings = json.readTree(close.getBody().readUtf8());
            assertEquals(2, settings.path("sequence").asInt());
            assertFalse(json.readTree(settings.path("settings").asText()).path("config").path("streaming_mode").asBoolean(true));
        }
    }

    @Test
    void sendsToChatWhenReplyFails() throws Exception {
        try (var server = new MockWebServer()) {
            server.start();
            enqueue(server, "{\"code\":0,\"tenant_access_token\":\"test-token\",\"expire\":7200}");
            enqueue(server, "{\"code\":123,\"msg\":\"sensitive\"}");
            enqueue(server, "{\"code\":0}");
            assertEquals("直接发送到会话", api(server).sendTextWithRoute("message", "chat", "hello", () -> true));
            server.takeRequest();
            server.takeRequest();
            var send = server.takeRequest();
            assertEquals("/open-apis/im/v1/messages?receive_id_type=chat_id", send.getPath());
            assertEquals("chat", json.readTree(send.getBody().readUtf8()).path("receive_id").asText());
        }
    }

    @Test
    void replacementDuringRejectedQuoteStopsDirectSendForBothFormats() throws Exception {
        for (boolean card : new boolean[]{true, false}) {
            try (var server = new MockWebServer()) {
                var current = new java.util.concurrent.atomic.AtomicBoolean(true);
                server.setDispatcher(new okhttp3.mockwebserver.Dispatcher() {
                    @Override
                    public MockResponse dispatch(okhttp3.mockwebserver.RecordedRequest request) {
                        if (request.getPath().contains("tenant_access_token")) {
                            return new MockResponse().setBody("{\"code\":0,\"tenant_access_token\":\"test-token\",\"expire\":7200}");
                        }
                        current.set(false);
                        return new MockResponse().setBody("{\"code\":123}");
                    }
                });
                server.start();
                var api = api(server);
                assertThrows(IllegalStateException.class, () -> {
                    if (card) api.sendCardWithRoute("message", "chat", "card", current::get);
                    else api.sendTextWithRoute("message", "chat", "hello", current::get);
                });
                assertEquals(2, server.getRequestCount());
                server.takeRequest();
                assertTrue(server.takeRequest().getPath().endsWith("/reply"));
            }
        }
    }

    @Test
    void cachesNamesAndFallsBackWithoutExposingResponse() throws Exception {
        try (var server = new MockWebServer()) {
            server.start();
            enqueue(server, "{\"code\":0,\"tenant_access_token\":\"test-token\",\"expire\":7200}");
            enqueue(server, "{\"code\":0,\"data\":{\"user\":{\"name\":\"Alice\"}}}");
            enqueue(server, "{\"code\":42,\"msg\":\"sensitive\"}");
            var api = api(server);
            assertEquals("Alice", api.senderName("ou_example"));
            assertEquals("Alice", api.senderName("ou_example"));
            assertEquals("ou_other", api.senderName("ou_other_long"));
            assertEquals(3, server.getRequestCount());
        }
    }

    @Test
    void hidesRemoteErrors() throws Exception {
        try (var server = new MockWebServer()) {
            server.start();
            enqueue(server, "{\"code\":123,\"msg\":\"sensitive\"}");
            var ex = assertThrows(IllegalStateException.class, () -> api(server).createCard("initial"));
            assertEquals("飞书接口调用失败", ex.getMessage());
            assertEquals(null, ex.getCause());
        }
    }

    @Test
    void reportsOnlyNumericFeishuErrorOnBadRequest() throws Exception {
        try (var server = new MockWebServer()) {
            server.start();
            enqueue(server, "{\"code\":0,\"tenant_access_token\":\"test-token\",\"expire\":7200}");
            server.enqueue(new MockResponse().setResponseCode(400)
                    .setBody("{\"code\":321,\"msg\":\"private\"}"));
            var error = assertThrows(FeishuApiException.class, () -> api(server).createCard("initial"));
            assertEquals(321, error.code());
            assertFalse(error.getMessage().contains("private"));
        }
    }

    @Test
    void doesNotSendToChatAfterUncertainReply() throws Exception {
        try (var server = new MockWebServer()) {
            server.start();
            enqueue(server, "{\"code\":0,\"tenant_access_token\":\"test-token\",\"expire\":7200}");
            server.enqueue(new MockResponse().setSocketPolicy(okhttp3.mockwebserver.SocketPolicy.DISCONNECT_AFTER_REQUEST));
            assertThrows(FeishuApiException.class, () -> api(server).sendText("message", "chat", "hello"));
            assertEquals(2, server.getRequestCount());
        }
    }

    private FeishuHttpApi api(MockWebServer server) {
        return new FeishuHttpApi(new OkHttpClient(), json,
                new ChannelCredentials("test-app", "test-secret"), server.url("/").toString());
    }

    private static void enqueue(MockWebServer server, String body) {
        server.enqueue(new MockResponse().setHeader("Content-Type", "application/json").setBody(body));
    }
}
