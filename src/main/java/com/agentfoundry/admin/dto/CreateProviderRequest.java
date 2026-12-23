package com.agentfoundry.admin.dto;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

import java.util.Map;

public record CreateProviderRequest(
        @NotBlank(message = "厂商名称不能为空")
        @Size(max = 64, message = "厂商名称最长 64 字符")
        String name,

        @NotBlank(message = "接口协议不能为空")
        String protocol,

        @NotBlank(message = "Base URL 不能为空")
        @Size(max = 512, message = "Base URL 最长 512 字符")
        String baseUrl,

        @NotBlank(message = "API Key 不能为空")
        String apiKey,

        Map<String, String> extraHeaders,

        @Min(value = 5, message = "超时时间不能小于 5 秒")
        @Max(value = 600, message = "超时时间不能大于 600 秒")
        Integer timeoutSeconds,

        Boolean enabled,

        @Size(max = 255, message = "备注最长 255 字符")
        String remark
) {
}
