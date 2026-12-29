package com.agentfoundry.model;

import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.LlmResponse;
import okhttp3.Response;
import okhttp3.ResponseBody;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.net.SocketTimeoutException;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

final class SseErrorHelper {

    private SseErrorHelper() {
    }

    static LlmApiException toApiException(
            Throwable throwable,
            Response response,
            LlmRequest request,
            CancellationToken cancellationToken,
            ObjectMapper objectMapper
    ) {
        if (cancellationToken != null && cancellationToken.isCancelled()) {
            return new LlmApiException(0, false, "请求已取消");
        }
        if (response != null) {
            int statusCode = response.code();
            String rawBody = readBodySafely(response);
            String extracted = extractErrorMessage(rawBody, response.message(), statusCode, objectMapper);
            String safeMessage = LlmApiException.sanitize(extracted, request.apiKey(), request.extraHeaders());
            return new LlmApiException(statusCode, LlmApiException.isRetryableStatus(statusCode), safeMessage, throwable);
        }
        boolean retryable = throwable instanceof SocketTimeoutException || throwable instanceof IOException;
        String detail = throwable != null && throwable.getMessage() != null
                ? throwable.getMessage()
                : "连接模型服务失败";
        return new LlmApiException(0, retryable, LlmApiException.sanitize(detail, request.apiKey(), request.extraHeaders()), throwable);
    }

    static LlmResponse awaitResponse(
            CompletableFuture<LlmResponse> future,
            int timeoutSeconds,
            CancellationToken cancellationToken,
            Runnable cancelAction
    ) {
        try {
            return future.get(timeoutSeconds + 5L, TimeUnit.SECONDS);
        } catch (TimeoutException ex) {
            cancelAction.run();
            throw new LlmApiException(0, true, "模型响应超时（超过 " + timeoutSeconds + " 秒）", ex);
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            cancelAction.run();
            throw new LlmApiException(0, false, "模型请求被中断", ex);
        } catch (ExecutionException ex) {
            Throwable cause = ex.getCause();
            if (cause instanceof LlmApiException apiEx) {
                throw apiEx;
            }
            if (cancellationToken != null && cancellationToken.isCancelled()) {
                throw new LlmApiException(0, false, "请求已取消");
            }
            throw new LlmApiException(0, false, cause != null ? cause.getMessage() : "模型调用异常", cause);
        }
    }

    private static String readBodySafely(Response response) {
        try (ResponseBody body = response.body()) {
            return body != null ? body.string() : "";
        } catch (IOException ex) {
            return "";
        }
    }

    private static String extractErrorMessage(
            String rawBody,
            String httpMessage,
            int statusCode,
            ObjectMapper objectMapper
    ) {
        if (rawBody != null && !rawBody.isBlank()) {
            try {
                JsonNode root = objectMapper.readTree(rawBody);
                JsonNode errorNode = root.path("error");
                if (errorNode.isObject() && errorNode.path("message").isString()) {
                    return "HTTP " + statusCode + ": " + errorNode.path("message").asString();
                }
                if (errorNode.isString()) {
                    return "HTTP " + statusCode + ": " + errorNode.asString();
                }
                if (root.path("message").isString()) {
                    return "HTTP " + statusCode + ": " + root.path("message").asString();
                }
            } catch (RuntimeException ignored) {
                // Non-JSON error body
            }
            return "HTTP " + statusCode + ": " + rawBody.trim();
        }
        return "HTTP " + statusCode + (httpMessage != null && !httpMessage.isBlank() ? ": " + httpMessage : "");
    }
}
