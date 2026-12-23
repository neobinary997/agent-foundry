package com.agentfoundry.auth;

import com.agentfoundry.persistence.entity.SysUserEntity;
import com.agentfoundry.persistence.mapper.SysUserMapper;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatIllegalStateException;
import static org.mockito.Mockito.*;

class InitialAdminInitializerTest {

    private final SysUserMapper users = mock(SysUserMapper.class);
    private final PasswordCodec passwords = new PasswordCodec(false);
    private final InitialAdminInitializer initializer = new InitialAdminInitializer(users, passwords);

    @BeforeEach
    void emptyTable() {
        when(users.findFirstIdForUpdate()).thenReturn(null);
    }

    @Test
    void createsOnlyAnEnabledSuperAdminWithMandatoryPasswordChange() {
        when(users.insert(any())).thenReturn(1);
        initializer.initialize(key -> switch (key) {
            case InitialAdminInitializer.USERNAME_ENV -> "  Root.Admin ";
            case InitialAdminInitializer.PASSWORD_ENV -> "example password";
            default -> throw new AssertionError();
        });
        ArgumentCaptor<SysUserEntity> captor = ArgumentCaptor.forClass(SysUserEntity.class);
        verify(users).insert(captor.capture());
        SysUserEntity user = captor.getValue();
        assertThat(user.getUsername()).isEqualTo("root.admin");
        assertThat(user.getDisplayName()).isEqualTo("root.admin");
        assertThat(user.getRole()).isEqualTo("SUPER_ADMIN");
        assertThat(user.getEnabled()).isTrue();
        assertThat(user.getMustChangePassword()).isTrue();
        assertThat(passwords.matches("example password", user.getPasswordHash())).isTrue();
        assertThat(user.toString()).doesNotContain("example password", user.getPasswordHash());
    }

    @Test
    void existingUserPreventsReadingEnvironmentAndRecreation() {
        when(users.findFirstIdForUpdate()).thenReturn(42L);
        initializer.initialize(key -> { throw new AssertionError(); });
        verify(users, never()).insert(any());
    }

    @Test
    void missingOrInvalidSettingsFailWithoutLeakingValues() {
        assertThatIllegalStateException().isThrownBy(() -> initializer.initialize(key -> null))
                .withMessageContaining(InitialAdminInitializer.USERNAME_ENV);
        assertThatIllegalStateException().isThrownBy(() -> initializer.initialize(key ->
                key.equals(InitialAdminInitializer.USERNAME_ENV) ? "admin" : "secret"))
                .withMessageContaining(InitialAdminInitializer.PASSWORD_ENV)
                .withMessageNotContaining("secret");
        verify(users, never()).insert(any());
    }
}
