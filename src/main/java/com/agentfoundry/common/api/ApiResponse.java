package com.agentfoundry.common.api;

public record ApiResponse<T>(
        String code,
        String message,
        T data,
        String requestId
) {
    public static <T> ApiResponse<T> ok(T data) {
        return new ApiResponse<>("OK", "success", data, RequestIdHolder.current());
    }

    public static ApiResponse<Void> ok() {
        return new ApiResponse<>("OK", "success", null, RequestIdHolder.current());
    }

    public static ApiResponse<Void> error(String code, String message) {
        return new ApiResponse<>(code, message, null, RequestIdHolder.current());
    }
}
