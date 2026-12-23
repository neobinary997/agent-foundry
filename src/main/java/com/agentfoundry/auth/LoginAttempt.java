package com.agentfoundry.auth;

public record LoginAttempt(Long userId, String username, CurrentUser user, String reasonCode,
                           long retryAfterSeconds) {
}
