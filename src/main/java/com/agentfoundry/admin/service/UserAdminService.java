package com.agentfoundry.admin.service;

import com.agentfoundry.admin.dto.CreateUserRequest;
import com.agentfoundry.admin.dto.PageResult;
import com.agentfoundry.admin.dto.UpdateUserRequest;
import com.agentfoundry.admin.dto.UserView;
import com.agentfoundry.auth.LoginSessions;
import com.agentfoundry.auth.PasswordCodec;
import com.agentfoundry.auth.UsernamePolicy;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.persistence.entity.SysUserEntity;
import com.agentfoundry.persistence.mapper.SysUserMapper;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.time.Clock;
import java.time.LocalDateTime;
import java.util.Set;

@Service
public class UserAdminService {

    private static final Set<String> ROLES = Set.of("ADMIN", "SUPER_ADMIN");

    private final SysUserMapper users;
    private final PasswordCodec passwords;
    private final LoginSessions sessions;
    private final Clock clock;

    public UserAdminService(SysUserMapper users, PasswordCodec passwords, LoginSessions sessions, Clock clock) {
        this.users = users;
        this.passwords = passwords;
        this.sessions = sessions;
        this.clock = clock;
    }

    @Transactional(readOnly = true)
    public PageResult<UserView> list(String keyword, String role, Boolean enabled, int page, int pageSize) {
        if (page < 1 || pageSize < 1 || pageSize > 100) {
            throw badRequest("分页参数无效");
        }
        String filterRole = role == null ? null : requireRole(role);
        String filterKeyword = keyword == null || keyword.isBlank() ? null : keyword.strip();
        long total = users.countUsers(filterKeyword, filterRole, enabled);
        var items = users.listUsers(filterKeyword, filterRole, enabled, (page - 1L) * pageSize, pageSize)
                .stream().map(UserView::from).toList();
        return new PageResult<>(items, total, page, pageSize);
    }

    @Transactional
    public UserView create(CreateUserRequest request) {
        String username;
        try {
            username = UsernamePolicy.normalize(request.username());
        } catch (IllegalArgumentException e) {
            throw badRequest("账号格式无效");
        }
        String displayName = requireDisplayName(request.displayName());
        String role = requireRole(request.role());
        String hash = encodePassword(request.temporaryPassword());
        lockAdministration();
        if (users.findByUsername(username) != null) {
            throw new BizException(ErrorCode.USERNAME_EXISTS, "账号已存在");
        }
        var user = new SysUserEntity();
        user.setUsername(username);
        user.setDisplayName(displayName);
        user.setRole(role);
        user.setEnabled(true);
        user.setMustChangePassword(true);
        user.setPasswordHash(hash);
        try {
            requireUpdate(users.insert(user));
        } catch (DuplicateKeyException e) {
            throw new BizException(ErrorCode.USERNAME_EXISTS, "账号已存在");
        }
        return UserView.from(user);
    }

    @Transactional
    public UserView update(long id, UpdateUserRequest request) {
        String displayName = requireDisplayName(request.displayName());
        String role = requireRole(request.role());
        lockAdministration();
        var user = requireLockedUser(id);
        boolean roleChanged = !role.equals(user.getRole());
        if (roleChanged && "SUPER_ADMIN".equals(user.getRole()) && Boolean.TRUE.equals(user.getEnabled())) {
            requireAnotherAvailableSuperAdmin(id);
        }
        if (roleChanged || !displayName.equals(user.getDisplayName())) {
            user.setDisplayName(displayName);
            user.setRole(role);
            requireUpdate(users.updateProfile(user));
        }
        if (roleChanged) {
            revokeAfterCommit(id);
        }
        return UserView.from(user);
    }

    @Transactional
    public UserView toggleEnabled(long id, long operatorId, boolean enabled) {
        if (!enabled && id == operatorId) {
            throw new BizException(ErrorCode.SELF_DISABLE_FORBIDDEN, "不能停用本人账号");
        }
        lockAdministration();
        var user = requireLockedUser(id);
        if (Boolean.TRUE.equals(user.getEnabled()) != enabled) {
            if (!enabled && "SUPER_ADMIN".equals(user.getRole())) {
                requireAnotherAvailableSuperAdmin(id);
            }
            user.setEnabled(enabled);
            requireUpdate(users.updateEnabled(user));
            if (!enabled) {
                revokeAfterCommit(id);
            }
        }
        return UserView.from(user);
    }

    @Transactional
    public void resetPassword(long id, String temporaryPassword) {
        String hash = encodePassword(temporaryPassword);
        lockAdministration();
        var user = requireLockedUser(id);
        user.setPasswordHash(hash);
        user.setMustChangePassword(true);
        user.setFailedLoginCount(0);
        user.setLockedUntil(null);
        requireUpdate(users.updatePassword(user));
        revokeAfterCommit(id);
    }

    private void lockAdministration() {
        // 所有管理写操作先锁同一行，避免并发降级或停用绕过保护。
        if (users.findFirstIdForUpdate() == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "用户不存在");
        }
    }

    private SysUserEntity requireLockedUser(long id) {
        var user = users.findByIdForUpdate(id);
        if (user == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "用户不存在");
        }
        return user;
    }

    private void requireAnotherAvailableSuperAdmin(long excludedId) {
        LocalDateTime now = LocalDateTime.ofInstant(clock.instant(), clock.getZone());
        boolean available = users.lockEnabledSuperAdmins().stream().anyMatch(user ->
                user.getId() != excludedId && (user.getLockedUntil() == null || !user.getLockedUntil().isAfter(now)));
        if (!available) {
            throw new BizException(ErrorCode.LAST_SUPER_ADMIN, "须保留至少一位可用的超级管理员");
        }
    }

    private void revokeAfterCommit(long id) {
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override public void afterCommit() {
                sessions.revokeAll(id);
            }
        });
    }

    private String encodePassword(String password) {
        try {
            return passwords.encode(password);
        } catch (IllegalArgumentException e) {
            throw badRequest("临时密码不符合密码规则");
        }
    }

    private static String requireDisplayName(String value) {
        String name = value == null ? "" : value.strip();
        if (name.isEmpty() || name.codePointCount(0, name.length()) > 64) {
            throw badRequest("显示名须为 1 至 64 个字符");
        }
        return name;
    }

    private static String requireRole(String role) {
        if (role == null || !ROLES.contains(role)) {
            throw badRequest("角色无效");
        }
        return role;
    }

    private static void requireUpdate(int count) {
        if (count != 1) {
            throw new IllegalStateException("更新用户失败");
        }
    }

    private static BizException badRequest(String message) {
        return new BizException(ErrorCode.BAD_REQUEST, message);
    }
}
