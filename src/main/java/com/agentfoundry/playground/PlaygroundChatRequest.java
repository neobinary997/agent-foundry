package com.agentfoundry.playground;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

public record PlaygroundChatRequest(
        @NotNull(message = "请选择 Agent")
        Long agentId,

        String sessionKey,

        @NotBlank(message = "消息内容不能为空")
        String message
) {
}
