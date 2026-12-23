package com.agentfoundry.playground;

import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

public record CreatePlaygroundSessionRequest(
        @NotNull(message = "请选择 Agent")
        Long agentId,

        @Size(max = 128, message = "会话标题最长 128 字符")
        String title
) {
}
