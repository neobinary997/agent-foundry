package com.agentfoundry.admin.dto;

import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

public record SaveModelRequest(
        @NotNull(message = "所属厂商不能为空")
        Long providerId,

        @NotBlank(message = "模型标识不能为空")
        @Size(max = 128, message = "模型标识最长 128 字符")
        String modelCode,

        @NotBlank(message = "模型展示名称不能为空")
        @Size(max = 128, message = "展示名称最长 128 字符")
        String displayName,

        @Min(value = 1024, message = "上下文窗口不能小于 1024")
        Integer contextWindow,

        @Min(value = 1, message = "最大输出 Token 必须大于 0")
        Integer maxOutputTokens,

        Boolean supportTools,

        Boolean supportReasoning,

        Boolean enabled
) {
}
