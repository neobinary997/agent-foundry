package com.agentfoundry.admin.dto;

import jakarta.validation.constraints.NotBlank;

public record UpdateUserRequest(@NotBlank String displayName, @NotBlank String role) {
}
