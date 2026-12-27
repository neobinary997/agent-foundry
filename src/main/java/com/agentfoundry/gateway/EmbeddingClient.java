package com.agentfoundry.gateway;


import com.agentfoundry.common.concurrent.CancellationToken;
import java.util.List;
import java.util.Map;

public interface EmbeddingClient {

    record Request(String baseUrl, String apiKey, Map<String, String> extraHeaders,
                   String modelCode, List<String> inputs, int timeoutSeconds) {
        public Request {
            extraHeaders = extraHeaders == null ? Map.of() : Map.copyOf(extraHeaders);
            inputs = List.copyOf(inputs);
        }

        @Override
        public String toString() {
            return "EmbeddingRequest[inputsCount=" + inputs.size() + ", timeoutSeconds=" + timeoutSeconds + "]";
        }
    }

    record Result(List<float[]> vectors, Integer promptTokens) {
        public Result {
            vectors = List.copyOf(vectors);
        }
    }

    /** 输出向量按请求中的文本顺序排列。 */
    Result embed(Request request, CancellationToken token);
}
