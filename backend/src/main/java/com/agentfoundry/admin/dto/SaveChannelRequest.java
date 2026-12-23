package com.agentfoundry.admin.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

public record SaveChannelRequest(@NotBlank @Size(max = 64) String name, @NotBlank String type,
                                 Long agentId, @Size(max = 255) String appId,
                                 @Size(max = 1024) String appSecret, Boolean enabled,
                                 @NotNull PendingAction pendingAction) {
    @Override
    public String toString() {
        return "SaveChannelRequest[redacted]";
    }

    public enum PendingAction { REPLAY, IGNORE }
}
