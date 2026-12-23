package com.agentfoundry.admin.dto;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

import java.util.Map;

public record SaveMcpServerRequest(
        @NotBlank(message = "MCP 服务名称不能为空")
        @Size(max = 64, message = "MCP 服务名称最长 64 字符")
        String name,

        @Size(max = 255, message = "功能说明最长 255 字符")
        String description,

        @NotBlank(message = "传输类型不能为空")
        String transportType,

        @NotBlank(message = "端点 URL 不能为空")
        @Size(max = 512, message = "端点 URL 最长 512 字符")
        String endpointUrl,

        Map<String, String> authHeaders,

        Boolean clearAuthHeaders,

        // 仅用于编辑。未传的项保持不变，值为 null 的项删除。
        Map<String, String> headerChanges,

        @Min(value = 3, message = "工具超时时间不能小于 3 秒")
        @Max(value = 300, message = "工具超时时间不能大于 300 秒")
        Integer timeoutSeconds,

        Boolean enabled
) {
}
