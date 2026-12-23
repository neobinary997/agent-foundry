package com.agentfoundry.admin;

import com.agentfoundry.admin.dto.CreateUserRequest;
import com.agentfoundry.admin.dto.UpdateUserRequest;
import com.agentfoundry.admin.service.UserAdminService;
import com.agentfoundry.auth.LoginSessions;
import com.agentfoundry.auth.PasswordCodec;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.persistence.entity.SysUserEntity;
import com.agentfoundry.persistence.mapper.SysUserMapper;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.time.Clock;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

class UserAdminServiceTest {

    private final SysUserMapper users = mock(SysUserMapper.class);
    private final PasswordCodec passwords = mock(PasswordCodec.class);
    private final LoginSessions sessions = mock(LoginSessions.class);
    private final Clock clock = Clock.fixed(Instant.parse("2026-01-01T00:00:00Z"), ZoneOffset.UTC);
    private final UserAdminService service = new UserAdminService(users, passwords, sessions, clock);

    @BeforeEach
    void beginSynchronization() {
        TransactionSynchronizationManager.initSynchronization();
    }

    @AfterEach
    void endSynchronization() {
        TransactionSynchronizationManager.clearSynchronization();
    }

    @Test
    void createsNormalizedAccountWithTemporaryPassword() {
        when(passwords.encode("temporary password")).thenReturn("hash");
        when(users.findFirstIdForUpdate()).thenReturn(1L);
        when(users.insert(any())).thenAnswer(call -> {
            SysUserEntity user = call.getArgument(0);
            user.setId(2L);
            return 1;
        });
        var result = service.create(new CreateUserRequest(" Example ", " 示例 ", "ADMIN", "temporary password"));
        assertThat(result.username()).isEqualTo("example");
        assertThat(result.displayName()).isEqualTo("示例");
        assertThat(result.enabled()).isTrue();
        assertThat(result.mustChangePassword()).isTrue();
        verify(users).findByUsername("example");
    }

    @Test
    void rejectsDuplicateWithoutInserting() {
        when(passwords.encode(any())).thenReturn("hash");
        when(users.findFirstIdForUpdate()).thenReturn(1L);
        when(users.findByUsername("example")).thenReturn(user(2, "ADMIN"));
        assertThatThrownBy(() -> service.create(new CreateUserRequest("Example", "示例", "ADMIN", "temporary password")))
                .isInstanceOfSatisfying(BizException.class, ex -> assertThat(ex.errorCode()).isEqualTo(ErrorCode.USERNAME_EXISTS));
        verify(users, never()).insert(any());
    }

    @Test
    void cannotDisableSelf() {
        assertThatThrownBy(() -> service.toggleEnabled(1, 1, false))
                .isInstanceOfSatisfying(BizException.class, ex -> assertThat(ex.errorCode()).isEqualTo(ErrorCode.SELF_DISABLE_FORBIDDEN));
        verifyNoInteractions(users, sessions);
    }

    @Test
    void cannotDemoteLastAvailableSuperAdminWhenOthersLocked() {
        SysUserEntity target = user(1, "SUPER_ADMIN");
        SysUserEntity locked = user(2, "SUPER_ADMIN");
        locked.setLockedUntil(LocalDateTime.of(2026, 1, 1, 0, 15));
        when(users.findFirstIdForUpdate()).thenReturn(1L);
        when(users.findByIdForUpdate(1L)).thenReturn(target);
        when(users.lockEnabledSuperAdmins()).thenReturn(List.of(target, locked));
        assertThatThrownBy(() -> service.update(1, new UpdateUserRequest("示例", "ADMIN")))
                .isInstanceOfSatisfying(BizException.class, ex -> assertThat(ex.errorCode()).isEqualTo(ErrorCode.LAST_SUPER_ADMIN));
        verify(users, never()).updateProfile(any());
        verifyNoInteractions(sessions);
    }

    @Test
    void disablingAndRoleChangesRevokeOnlyAfterCommit() {
        var target = user(2, "ADMIN");
        when(users.findFirstIdForUpdate()).thenReturn(1L);
        when(users.findByIdForUpdate(2L)).thenReturn(target);
        when(users.updateEnabled(target)).thenReturn(1);
        when(users.updateProfile(target)).thenReturn(1);
        service.toggleEnabled(2, 1, false);
        service.update(2, new UpdateUserRequest("示例", "SUPER_ADMIN"));
        verifyNoInteractions(sessions);
        var callbacks = TransactionSynchronizationManager.getSynchronizations();
        assertThat(callbacks).hasSize(2);
        callbacks.forEach(callback -> callback.afterCommit());
        verify(sessions, times(2)).revokeAll(2);
    }

    @Test
    void resetClearsLockAndRequiresPasswordChangeAfterCommit() {
        var target = user(2, "ADMIN");
        when(users.findFirstIdForUpdate()).thenReturn(1L);
        when(users.findByIdForUpdate(2L)).thenReturn(target);
        when(passwords.encode(any())).thenReturn("hash");
        when(users.updatePassword(target)).thenReturn(1);
        service.resetPassword(2, "temporary password");
        assertThat(target.getPasswordHash()).isEqualTo("hash");
        assertThat(target.getMustChangePassword()).isTrue();
        assertThat(target.getLockedUntil()).isNull();
        verifyNoInteractions(sessions);
        TransactionSynchronizationManager.getSynchronizations().forEach(callback -> callback.afterCommit());
        verify(sessions).revokeAll(2);
    }

    @Test
    void rejectsInvalidPageAndRoleBeforeQuery() {
        assertThatThrownBy(() -> service.list(null, null, null, 0, 20)).isInstanceOf(BizException.class);
        assertThatThrownBy(() -> service.list(null, "OWNER", null, 1, 20)).isInstanceOf(BizException.class);
        verifyNoInteractions(users);
    }

    private static SysUserEntity user(long id, String role) {
        var user = new SysUserEntity();
        user.setId(id);
        user.setUsername("example");
        user.setDisplayName("示例");
        user.setRole(role);
        user.setEnabled(true);
        user.setMustChangePassword(false);
        return user;
    }
}
