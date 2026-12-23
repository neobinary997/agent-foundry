package com.agentfoundry.admin;

import com.agentfoundry.admin.service.LoginLogListener;
import com.agentfoundry.admin.service.LoginLogWriter;
import com.agentfoundry.auth.LoginEvent;
import com.agentfoundry.common.api.RequestIdHolder;
import com.agentfoundry.persistence.entity.SysLoginLogEntity;
import com.agentfoundry.persistence.mapper.SysLoginLogMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;

import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneOffset;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.*;

@ExtendWith(OutputCaptureExtension.class)
class LoginLogListenerTest {
    private final SysLoginLogMapper logs = mock(SysLoginLogMapper.class);
    private final LoginLogListener listener = new LoginLogListener(new LoginLogWriter(logs));
    private final Instant time = Instant.parse("2026-12-01T03:04:05Z");
    private final LoginEvent event = new LoginEvent(null, "alice", "127.0.0.1", "LOGIN",
            "LOCKED", "LIMIT_REACHED", time);

    @Test
    void writesExactlyOneUtcRecord() {
        var record = new SysLoginLogEntity(null, null, "alice", "127.0.0.1", "LOGIN", "LOCKED",
                "LIMIT_REACHED", LocalDateTime.ofInstant(time, ZoneOffset.UTC));
        when(logs.insert(record)).thenReturn(1);
        listener.onLoginEvent(event);
        verify(logs).insert(record);
        verifyNoMoreInteractions(logs);
    }

    @Test
    void writeFailureDoesNotExposeExceptionOrInterruptAuthentication(CapturedOutput output) {
        when(logs.insert(any())).thenThrow(new IllegalStateException("sensitive database detail"));
        RequestIdHolder.set("test-request");
        try {
            listener.onLoginEvent(event);
            assertThat(output.getAll()).contains("test-request").doesNotContain("sensitive database detail", "alice");
        } finally {
            RequestIdHolder.clear();
        }
    }
}
