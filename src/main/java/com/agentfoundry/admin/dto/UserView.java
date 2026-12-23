package com.agentfoundry.admin.dto;

import com.agentfoundry.persistence.entity.SysUserEntity;

import java.time.Instant;
import java.time.ZoneOffset;

public record UserView(long id, String username, String displayName, String role, boolean mustChangePassword,
                       boolean enabled, Instant lastLoginAt) {

    public static UserView from(SysUserEntity user) {
        return new UserView(user.getId(), user.getUsername(), user.getDisplayName(), user.getRole(),
                Boolean.TRUE.equals(user.getMustChangePassword()), Boolean.TRUE.equals(user.getEnabled()),
                user.getLastLoginAt() == null ? null : user.getLastLoginAt().toInstant(ZoneOffset.UTC));
    }
}
