package com.agentfoundry.auth;

public record CurrentUser(long id, String username, String displayName, String role, boolean mustChangePassword) {
}
