package com.agentfoundry.auth;

import jakarta.validation.constraints.NotBlank;

public record UpdateUserRequest(@NotBlank String displayName, @NotBlank String role) {
}
