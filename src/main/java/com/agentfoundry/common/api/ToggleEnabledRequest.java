package com.agentfoundry.common.api;

import jakarta.validation.constraints.NotNull;

public record ToggleEnabledRequest(
        @NotNull(message = "enabled 不能为空")
        Boolean enabled
) {
}
