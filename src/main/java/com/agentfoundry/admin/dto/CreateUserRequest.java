package com.agentfoundry.admin.dto;

import jakarta.validation.constraints.NotBlank;

public record CreateUserRequest(
        @NotBlank String username,
        @NotBlank String displayName,
        @NotBlank String role,
        @NotBlank String temporaryPassword
) {
    @Override public String toString() { return "CreateUserRequest[redacted]"; }
}
