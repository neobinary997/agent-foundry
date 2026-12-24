package com.agentfoundry.admin.dto;

import jakarta.validation.constraints.Max;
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

        Integer contextWindow,

        @Min(value = 1, message = "最大输出 Token 必须大于 0")
        Integer maxOutputTokens,

        Boolean supportTools,

        Boolean supportReasoning,

        Boolean enabled,

        String modelType,

        @Min(value = 1, message = "向量维度必须大于 0")
        @Max(value = 16000, message = "向量维度不能超过 16000")
        Integer embeddingDimension,

        @Min(value = 1, message = "单条最大输入 Token 必须大于 0")
        Integer maxInputTokens
) {
}
