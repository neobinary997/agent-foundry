package com.agentfoundry.gateway;


import com.agentfoundry.common.concurrent.CancellationToken;
import okhttp3.OkHttpClient;
import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import okhttp3.mockwebserver.SocketPolicy;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class OpenAiCompatibleEmbeddingClientTest {

    private final ObjectMapper mapper = new ObjectMapper();
    private final EmbeddingClient client = new OpenAiCompatibleEmbeddingClient(new OkHttpClient(), mapper);
    private final MockWebServer server = new MockWebServer();

    @BeforeEach
    void start() throws IOException {
        server.start();
    }

    @AfterEach
    void stop() throws IOException {
        server.shutdown();
    }

    private EmbeddingClient.Request request(int timeout) {
        return new EmbeddingClient.Request(server.url("/v1/chat/completions/").toString(),
                "key-secret", Map.of("X-Extra", "header-secret"), "embed-model",
                List.of("private-document", "another-document"), timeout);
    }

    @Test
    void sendsBatchAndReordersVectorsByResponseIndex() throws Exception {
        server.enqueue(new MockResponse().setBody("""
                {"data":[{"index":1,"embedding":[0.5,0.75]},{"index":0,"embedding":[-1,0]}],
                 "usage":{"prompt_tokens":9}}
                """));
        EmbeddingClient.Request request = request(10);
        assertThat(request.toString()).doesNotContain("key-secret", "header-secret", "private-document");
        var result = client.embed(request, CancellationToken.none());
        var sent = server.takeRequest(1, TimeUnit.SECONDS);
        assertThat(sent.getPath()).isEqualTo("/v1/embeddings");
        assertThat(sent.getHeader("Authorization")).isEqualTo("Bearer key-secret");
        assertThat(sent.getHeader("X-Extra")).isEqualTo("header-secret");
        var body = mapper.readTree(sent.getBody().readUtf8());
        assertThat(body.path("model").asString()).isEqualTo("embed-model");
        assertThat(body.path("input")).isEqualTo(mapper.valueToTree(request.inputs()));
        assertThat(result.vectors().get(0)).containsExactly(-1f, 0f);
        assertThat(result.vectors().get(1)).containsExactly(0.5f, 0.75f);
        assertThat(result.promptTokens()).isEqualTo(9);
    }

    @Test
    void sharedBaseUrlSupportsEitherFullEndpointAndMissingUsage() {
        assertThat(LlmUrlUtils.buildOpenAiChatUrl("https://example.org/edge/v1/embeddings/"))
                .isEqualTo("https://example.org/edge/v1/chat/completions");
        for (String base : List.of("https://example.org", "https://example.org/v1/", "https://example.org/v1/embeddings")) {
            assertThat(LlmUrlUtils.buildOpenAiEmbeddingsUrl(base)).isEqualTo("https://example.org/v1/embeddings");
        }
        server.enqueue(new MockResponse().setBody("""
                {"data":[{"index":0,"embedding":[1]},{"index":1,"embedding":[-1]}]}
                """));
        assertThat(client.embed(request(10), CancellationToken.none()).promptTokens()).isNull();
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "[]",
            "[{\"index\":0,\"embedding\":[1]}]",
            "[{\"index\":0,\"embedding\":[1]},{\"index\":0,\"embedding\":[2]}]",
            "[{\"index\":0,\"embedding\":[1]},{\"index\":2,\"embedding\":[3]}]",
            "[{\"index\":0,\"embedding\":[1]},{\"index\":1,\"embedding\":[1,2]}]",
            "[{\"index\":0,\"embedding\":[0]},{\"index\":1,\"embedding\":[2]}]",
            "[{\"index\":0,\"embedding\":[1e99]},{\"index\":1,\"embedding\":[2]}]",
            "[{\"index\":0,\"embedding\":[\"1\"]},{\"index\":1,\"embedding\":[2]}]",
            "private-document key-secret header-secret"
    })
    void rejectsIncompleteOrMalformedDataWithoutExposingResponse(String data) {
        server.enqueue(new MockResponse().setBody("{\"data\":" + data + "}"));
        assertThatThrownBy(() -> client.embed(request(10), CancellationToken.none()))
                .isInstanceOf(LlmApiException.class)
                .hasNoCause()
                .hasMessageNotContaining("key-secret")
                .hasMessageNotContaining("private-document")
                .hasMessageNotContaining("header-secret");
    }

    @Test
    void doesNotExposeRemoteErrorOrFollowRedirects() {
        server.enqueue(new MockResponse().setResponseCode(429).setBody("key-secret header-secret private-document"));
        server.enqueue(new MockResponse().setResponseCode(307).setHeader("Location", server.url("/moved")));
        for (int code : List.of(429, 307)) {
            assertThatThrownBy(() -> client.embed(request(2), CancellationToken.none()))
                    .isInstanceOf(LlmApiException.class)
                    .hasMessage("向量模型调用失败 (HTTP " + code + ")").hasNoCause();
        }
        assertThat(server.getRequestCount()).isEqualTo(2);
    }

    @Test
    void cancellingDisconnectsInFlightCallAndPreventsNextBatch() throws Exception {
        server.enqueue(new MockResponse().setSocketPolicy(SocketPolicy.NO_RESPONSE));
        var token = new CancellationToken();
        var result = CompletableFuture.supplyAsync(() -> client.embed(request(10), token));
        assertThat(server.takeRequest(2, TimeUnit.SECONDS)).isNotNull();
        token.cancel();
        assertThatThrownBy(() -> result.get(2, TimeUnit.SECONDS))
                .hasCauseInstanceOf(LlmApiException.class).hasRootCauseMessage("请求已取消");
        assertThatThrownBy(() -> client.embed(request(10), token))
                .isInstanceOf(LlmApiException.class).hasMessage("请求已取消");
        assertThat(server.getRequestCount()).isOne();
    }

    @Test
    void enforcesCallTimeout() {
        server.enqueue(new MockResponse().setSocketPolicy(SocketPolicy.NO_RESPONSE));
        assertThatThrownBy(() -> client.embed(request(1), CancellationToken.none()))
                .isInstanceOf(LlmApiException.class).hasMessage("向量模型请求超时");
    }
}
