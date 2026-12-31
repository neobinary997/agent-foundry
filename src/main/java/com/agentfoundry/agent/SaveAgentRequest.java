package com.agentfoundry.agent;

import jakarta.validation.constraints.DecimalMax;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import jakarta.validation.constraints.Size;

import java.math.BigDecimal;
import java.util.List;

public record SaveAgentRequest(
        @NotBlank(message = "Agent 名称不能为空")
        @Size(max = 64, message = "Agent 名称最长 64 字符")
        String name,

        @Size(max = 255, message = "职责说明最长 255 字符")
        String description,

        String runtimeType,

        String runtimeConfigJson,

        Long modelId,

        @NotBlank(message = "系统提示词不能为空")
        String systemPrompt,

        @DecimalMin(value = "0.00", message = "采样温度不能小于 0")
        @DecimalMax(value = "2.00", message = "采样温度不能大于 2")
        BigDecimal temperature,

        @Min(value = 1, message = "maxTokens 必须大于 0")
        Integer maxTokens,

        @Min(value = 1, message = "maxSteps 允许范围为 1 ~ 30")
        @Max(value = 30, message = "maxSteps 允许范围为 1 ~ 30")
        Integer maxSteps,

        @Min(value = 10, message = "任务总超时时间不能小于 10 秒")
        @Max(value = 3600, message = "任务总超时时间不能大于 3600 秒")
        Integer runTimeoutSeconds,

        @Min(value = 500, message = "工具结果截断字符数不能小于 500")
        @Max(value = 200000, message = "工具结果截断字符数不能大于 200000")
        Integer toolResultMaxChars,

        @Min(value = 1, message = "历史窗口条数不能小于 1")
        @Max(value = 200, message = "历史窗口条数不能大于 200")
        Integer historyWindowSize,

        Boolean enabled,

        List<AgentMcpBindingItem> mcpBindings,

        List<@NotNull @Positive Long> knowledgeBaseIds,
        @Min(1) @Max(20) Integer knowledgeTopK,
        @DecimalMin("-1") @DecimalMax("1") Double knowledgeMinScore,
        @Min(100) @Max(50000) Integer knowledgeMaxChars,
        String knowledgeMode,
        @Size(max = 64) List<@NotNull @Positive Long> skillIds
) {
}
