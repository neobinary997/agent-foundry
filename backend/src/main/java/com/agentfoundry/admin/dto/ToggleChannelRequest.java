package com.agentfoundry.admin.dto;

import jakarta.validation.constraints.NotNull;

public record ToggleChannelRequest(@NotNull Boolean enabled, SaveChannelRequest.PendingAction pendingAction) {
}
