package com.agentfoundry.channel.feishu;

import com.agentfoundry.channel.ChannelCredentials;
import okhttp3.HttpUrl;
import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.RequestBody;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.locks.ReentrantLock;
import java.util.function.BooleanSupplier;

public final class FeishuHttpApi implements FeishuCardApi {
    private static final MediaType JSON = MediaType.get("application/json; charset=utf-8");
    private final OkHttpClient client;
    private final ObjectMapper json;
    private final ChannelCredentials credentials;
    private final HttpUrl baseUrl;
    private volatile Token token;
    private final ReentrantLock tokenLock = new ReentrantLock();
    private final Map<String, CachedName> names = new LinkedHashMap<>(32, 0.75f, true);

    public FeishuHttpApi(OkHttpClient client, ObjectMapper json, ChannelCredentials credentials) {
        this(client, json, credentials, "https://open.feishu.cn/");
    }

    FeishuHttpApi(OkHttpClient client, ObjectMapper json, ChannelCredentials credentials, String baseUrl) {
        this.client = client.newBuilder()
                .connectTimeout(5, TimeUnit.SECONDS)
                .readTimeout(10, TimeUnit.SECONDS)
                .writeTimeout(10, TimeUnit.SECONDS)
                .callTimeout(15, TimeUnit.SECONDS)
                .retryOnConnectionFailure(false)
                .followRedirects(false)
                .followSslRedirects(false)
                .build();
        this.json = json;
        this.credentials = credentials;
        this.baseUrl = HttpUrl.get(baseUrl);
    }

    @Override
    public String createCard(String initialText) {
        var card = Map.of(
                "schema", "2.0",
                "config", Map.of("streaming_mode", true),
                "body", Map.of("elements", java.util.List.of(Map.of(
                        "tag", "markdown", "element_id", "main_md", "content", initialText))));
        JsonNode result = call("POST", path("cardkit", "v1", "cards"),
                Map.of("type", "card_json", "data", encode(card)));
        return required(result.path("data").path("card_id"));
    }

    @Override
    public void sendCard(String messageId, String chatId, String cardId) {
        sendCardWithRoute(messageId, chatId, cardId, () -> true);
    }

    @Override
    public String sendCardWithRoute(String messageId, String chatId, String cardId, BooleanSupplier current) {
        return send(messageId, chatId, "interactive",
                encode(Map.of("type", "card", "data", Map.of("card_id", cardId))), current);
    }

    @Override
    public void updateCard(String cardId, String text, int sequence) {
        call("PUT", path("cardkit", "v1", "cards", cardId, "elements", "main_md", "content"),
                Map.of("content", text, "sequence", sequence, "uuid", UUID.randomUUID().toString()));
    }

    @Override
    public void closeCard(String cardId, int sequence) {
        call("PATCH", path("cardkit", "v1", "cards", cardId, "settings"),
                Map.of("settings", encode(Map.of("config", Map.of("streaming_mode", false))),
                        "sequence", sequence, "uuid", UUID.randomUUID().toString()));
    }

    @Override
    public void sendText(String messageId, String chatId, String text) {
        sendTextWithRoute(messageId, chatId, text, () -> true);
    }

    @Override
    public String sendTextWithRoute(String messageId, String chatId, String text, BooleanSupplier current) {
        return send(messageId, chatId, "text", encode(Map.of("text", text)), current);
    }

    private String send(String messageId, String chatId, String type, String content, BooleanSupplier current) {
        if (messageId != null && !messageId.isBlank()) {
            try {
                sendMessage(current, path("im", "v1", "messages", messageId, "reply"),
                        Map.of("msg_type", type, "content", content));
                return "引用回复";
            } catch (FeishuApiException ex) {
                if (ex.uncertain()) {
                    throw ex;
                }
                // A confirmed API rejection permits a direct chat send.
            }
        }
        HttpUrl url = path("im", "v1", "messages").newBuilder()
                .addQueryParameter("receive_id_type", "chat_id").build();
        sendMessage(current, url, Map.of("receive_id", chatId, "msg_type", type, "content", content));
        return "直接发送到会话";
    }

    private void sendMessage(BooleanSupplier current, HttpUrl destination, Object body) {
        String bearer = accessToken();
        // Token refresh and a rejected quote can both outlive the connection that accepted the message.
        if (!current.getAsBoolean()) throw new IllegalStateException("渠道连接已更换");
        request("POST", destination, body, bearer);
    }

    public String botOpenId() {
        return required(call("GET", path("bot", "v3", "info"), null).path("bot").path("open_id"));
    }

    public String senderName(String openId) {
        if (openId == null || openId.isBlank()) {
            return "用户";
        }
        synchronized (names) {
            CachedName cached = names.get(openId);
            if (cached != null && cached.expires().isAfter(Instant.now())) {
                return cached.name();
            }
        }
        String name = openId.length() <= 8 ? openId : openId.substring(0, 8);
        try {
            HttpUrl url = path("contact", "v3", "users", openId).newBuilder()
                    .addQueryParameter("user_id_type", "open_id").build();
            JsonNode user = request("GET", url, null, accessToken(), true).path("data").path("user").path("name");
            if (!user.asText("").isBlank()) {
                name = user.asText();
            }
        } catch (IllegalStateException ex) {
            // Contact permission is optional.
        }
        synchronized (names) {
            names.put(openId, new CachedName(name, Instant.now().plusSeconds(300)));
            if (names.size() > 256) {
                names.remove(names.keySet().iterator().next());
            }
        }
        return name;
    }

    private String accessToken() {
        Token current = token;
        Instant now = Instant.now();
        if (current != null && now.isBefore(current.refreshAt())) {
            return current.value();
        }
        if (current != null && now.isBefore(current.expiresAt()) && !tokenLock.tryLock()) {
            return current.value();
        }
        if (current == null || !now.isBefore(current.expiresAt())) {
            tokenLock.lock();
        }
        try {
            current = token;
            if (current != null && Instant.now().isBefore(current.refreshAt())) {
                return current.value();
            }
            JsonNode result = request("POST", path("auth", "v3", "tenant_access_token", "internal"),
                    Map.of("app_id", credentials.appId(), "app_secret", credentials.appSecret()), null);
            String fresh = required(result.path("tenant_access_token"));
            long seconds = result.path("expire").asLong(0);
            if (seconds <= 0) {
                throw failure();
            }
            Instant issued = Instant.now();
            long lifetime = Math.min(seconds, 7200);
            token = new Token(fresh, issued.plusSeconds(Math.max(0, lifetime - 60)), issued.plusSeconds(lifetime));
            return fresh;
        } finally {
            tokenLock.unlock();
        }
    }

    private JsonNode call(String method, HttpUrl url, Object body) {
        return request(method, url, body, accessToken());
    }

    private JsonNode request(String method, HttpUrl url, Object body, String bearer) {
        return request(method, url, body, bearer, false);
    }

    private JsonNode request(String method, HttpUrl url, Object body, String bearer, boolean shortTimeout) {
        try {
            Request.Builder builder = new Request.Builder().url(url);
            if (bearer != null) {
                builder.header("Authorization", "Bearer " + bearer);
            }
            builder.method(method, body == null ? null : RequestBody.create(encode(body), JSON));
            var call = client.newCall(builder.build());
            if (shortTimeout) {
                call.timeout().timeout(2, TimeUnit.SECONDS);
            }
            try (var response = call.execute()) {
                if (response.body() == null) {
                    throw new FeishuApiException(0, true);
                }
                JsonNode result = json.readTree(response.body().string());
                int code = result == null ? -1 : result.path("code").asInt(-1);
                if (!response.isSuccessful() || code != 0) {
                    boolean uncertain = response.code() >= 500 || response.code() == 408 || code <= 0;
                    throw new FeishuApiException(Math.max(0, code), uncertain);
                }
                return result;
            }
        } catch (FeishuApiException ex) {
            throw ex;
        } catch (IOException | RuntimeException ex) {
            throw new FeishuApiException(0, true);
        }
    }

    private HttpUrl path(String... segments) {
        HttpUrl.Builder builder = baseUrl.newBuilder().addPathSegment("open-apis");
        for (String segment : segments) {
            builder.addPathSegment(segment);
        }
        return builder.build();
    }

    private String encode(Object value) {
        try {
            return json.writeValueAsString(value);
        } catch (RuntimeException ex) {
            throw failure();
        }
    }

    private static String required(JsonNode node) {
        String value = node.asText("");
        if (value.isBlank()) {
            throw failure();
        }
        return value;
    }

    private static IllegalStateException failure() {
        return new IllegalStateException("飞书接口调用失败");
    }

    private record Token(String value, Instant refreshAt, Instant expiresAt) {
        @Override
        public String toString() {
            return "Token[redacted]";
        }
    }

    private record CachedName(String name, Instant expires) {
    }
}
