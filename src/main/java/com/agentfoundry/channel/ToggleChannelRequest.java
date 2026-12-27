package com.agentfoundry.channel;

import jakarta.validation.constraints.NotNull;

public record ToggleChannelRequest(@NotNull Boolean enabled, SaveChannelRequest.PendingAction pendingAction) {
}
