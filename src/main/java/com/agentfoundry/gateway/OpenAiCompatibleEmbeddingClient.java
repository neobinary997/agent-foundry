package com.agentfoundry.gateway;


import com.agentfoundry.common.concurrent.CancellationToken;
import okhttp3.Call;
import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.RequestBody;
import okhttp3.Response;
import org.springframework.stereotype.Component;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.io.InterruptedIOException;
import java.util.Arrays;
import java.util.Map;
import java.util.concurrent.TimeUnit;

@Component
public class OpenAiCompatibleEmbeddingClient implements EmbeddingClient {

    private static final MediaType JSON = MediaType.get("application/json; charset=utf-8");
    private static final int MAX_RESPONSE_BYTES = 16 * 1024 * 1024;

    private final OkHttpClient http;
    private final ObjectMapper mapper;

    public OpenAiCompatibleEmbeddingClient(OkHttpClient http, ObjectMapper mapper) {
        this.http = http.newBuilder().followRedirects(false).build();
        this.mapper = mapper;
    }

    @Override
    public Result embed(Request request, CancellationToken token) {
        if (request.timeoutSeconds() <= 0 || request.inputs().isEmpty()
                || request.inputs().stream().anyMatch(String::isBlank)) {
            throw new LlmApiException(0, false, "向量请求参数无效");
        }
        checkCancelled(token);
        Call call = prepare(request);
        Runnable cancel = call::cancel;
        token.onCancel(cancel);
        try (Response response = call.execute()) {
            if (!response.isSuccessful()) {
                throw new LlmApiException(response.code(), LlmApiException.isRetryableStatus(response.code()),
                        "向量模型调用失败 (HTTP " + response.code() + ")");
            }
            if (response.body() == null || response.body().source().request(MAX_RESPONSE_BYTES + 1L)) {
                throw new LlmApiException(0, false, "向量模型响应为空或过大");
            }
            Result result = decode(mapper.readTree(response.body().byteStream()), request.inputs().size());
            checkCancelled(token);
            return result;
        } catch (LlmApiException ex) {
            throw ex;
        } catch (IOException ex) {
            checkCancelled(token);
            throw new LlmApiException(0, true, ex instanceof InterruptedIOException
                    ? "向量模型请求超时" : "向量模型连接失败");
        } catch (RuntimeException ex) {
            // 远端响应和解析异常可能包含原文或凭据，不附带异常链。
            throw new LlmApiException(0, false, "向量模型响应格式无效");
        } finally {
            token.removeOnCancel(cancel);
        }
    }

    private Call prepare(Request request) {
        try {
            byte[] payload = mapper.writeValueAsBytes(Map.of(
                    "model", request.modelCode(), "input", request.inputs(), "encoding_format", "float"));
            var builder = new okhttp3.Request.Builder()
                    .url(LlmUrlUtils.buildOpenAiEmbeddingsUrl(request.baseUrl()))
                    .post(RequestBody.create(payload, JSON));
            request.extraHeaders().forEach(builder::header);
            Call call = http.newCall(builder.header("Authorization", "Bearer " + request.apiKey())
                    .header("Accept", "application/json").build());
            call.timeout().timeout(request.timeoutSeconds(), TimeUnit.SECONDS);
            return call;
        } catch (RuntimeException ex) {
            throw new LlmApiException(0, false, "向量模型请求配置无效");
        }
    }

    private static Result decode(JsonNode root, int count) {
        JsonNode data = root.path("data");
        if (!data.isArray() || data.size() != count) {
            throw new LlmApiException(0, false, "向量模型返回数量与输入不匹配");
        }
        float[][] vectors = new float[count][];
        int dimension = 0;
        for (JsonNode item : data) {
            JsonNode index = item.path("index");
            int i = index.isIntegralNumber() && index.canConvertToInt() ? index.intValue() : -1;
            if (i < 0 || i >= count || vectors[i] != null) {
                throw new LlmApiException(0, false, "向量模型返回索引无效或重复");
            }
            JsonNode values = item.path("embedding");
            if (!values.isArray() || values.isEmpty() || values.size() > 16000
                    || (dimension != 0 && values.size() != dimension)) {
                throw new LlmApiException(0, false, "向量模型返回维度无效或不一致");
            }
            dimension = values.size();
            float[] vector = new float[dimension];
            boolean nonzero = false;
            for (int j = 0; j < dimension; j++) {
                JsonNode value = values.get(j);
                if (!value.isNumber() || !Float.isFinite(value.floatValue())) {
                    throw new LlmApiException(0, false, "向量模型返回无效数值");
                }
                vector[j] = value.floatValue();
                nonzero |= vector[j] != 0;
            }
            if (!nonzero) {
                throw new LlmApiException(0, false, "向量模型返回全零向量，无法计算余弦相似度");
            }
            vectors[i] = vector;
        }
        JsonNode usage = root.path("usage").path("prompt_tokens");
        Integer tokens = usage.isIntegralNumber() && usage.canConvertToInt() && usage.intValue() >= 0
                ? usage.intValue() : null;
        return new Result(Arrays.asList(vectors), tokens);
    }

    private static void checkCancelled(CancellationToken token) {
        if (token.isCancelled()) {
            throw new LlmApiException(0, false, "请求已取消");
        }
    }
}
