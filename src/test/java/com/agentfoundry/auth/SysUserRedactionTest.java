package com.agentfoundry.auth;

import com.agentfoundry.persistence.entity.SysUserEntity;
import com.agentfoundry.persistence.mapper.SysUserMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;
import tools.jackson.databind.ObjectMapper;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.*;

@ExtendWith(OutputCaptureExtension.class)
class SysUserRedactionTest {

    @Test
    void bootstrapDoesNotExposeCredentials(CapturedOutput output) {
        SysUserMapper users = mock(SysUserMapper.class);
        when(users.findFirstIdForUpdate()).thenReturn(null);
        when(users.insert(any())).thenReturn(1);
        String password = "sample bootstrap input";
        new InitialAdminInitializer(users, new PasswordCodec(false)).initialize(key ->
                key.equals(InitialAdminInitializer.USERNAME_ENV) ? "sample.admin" : password);

        ArgumentCaptor<SysUserEntity> inserted = ArgumentCaptor.forClass(SysUserEntity.class);
        verify(users).insert(inserted.capture());
        SysUserEntity user = inserted.getValue();
        assertThat(output.getAll()).doesNotContain(password, user.getPasswordHash(), user.getUsername());
        assertThat(new ObjectMapper().writeValueAsString(user))
                .doesNotContain("passwordHash", password, user.getPasswordHash());
    }
}
