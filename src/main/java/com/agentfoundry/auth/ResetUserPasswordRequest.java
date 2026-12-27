package com.agentfoundry.auth;

import jakarta.validation.constraints.NotBlank;

public record ResetUserPasswordRequest(@NotBlank String temporaryPassword) {
    @Override public String toString() { return "ResetUserPasswordRequest[redacted]"; }
}
