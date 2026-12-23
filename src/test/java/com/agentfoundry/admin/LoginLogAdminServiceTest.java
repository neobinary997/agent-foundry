package com.agentfoundry.admin;

import com.agentfoundry.admin.service.LoginLogAdminService;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.persistence.entity.SysLoginLogEntity;
import com.agentfoundry.persistence.mapper.SysLoginLogMapper;
import org.junit.jupiter.api.Test;

import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.*;

class LoginLogAdminServiceTest {
    private final SysLoginLogMapper logs = mock(SysLoginLogMapper.class);
    private final LoginLogAdminService service = new LoginLogAdminService(logs);

    @Test
    void filtersByNormalizedUsernameAndUtcRangeBeforePaging() {
        Instant from = Instant.parse("2026-12-01T00:00:00Z");
        Instant to = Instant.parse("2026-12-02T00:00:00Z");
        LocalDateTime start = LocalDateTime.ofInstant(from, ZoneOffset.UTC);
        LocalDateTime end = LocalDateTime.ofInstant(to, ZoneOffset.UTC);
        when(logs.count(9L, "alice", "FAILURE", start, end)).thenReturn(3L);
        when(logs.findPage(9L, "alice", "FAILURE", start, end, 2, 2L)).thenReturn(List.of(
                new SysLoginLogEntity(7L, 9L, "alice", "127.0.0.1", "LOGIN", "FAILURE", "BAD_CREDENTIALS", start)));
        var page = service.list(9L, " Alice ", "failure", from, to, 2, 2);
        assertThat(page.total()).isEqualTo(3);
        assertThat(page.page()).isEqualTo(2);
        assertThat(page.items()).singleElement().satisfies(item -> {
            assertThat(item.createdAt()).isEqualTo(from);
            assertThat(item.reasonCode()).isEqualTo("BAD_CREDENTIALS");
        });
    }

    @Test
    void rejectsInvalidFiltersWithoutQuerying() {
        Instant time = Instant.parse("2026-12-01T00:00:00Z");
        assertBadRequest(() -> service.list(null, null, null, time, time, 1, 20));
        assertBadRequest(() -> service.list(null, "bad%name", null, null, null, 1, 20));
        assertBadRequest(() -> service.list(null, null, "OTHER", null, null, 1, 20));
        assertBadRequest(() -> service.list(null, null, null, null, null, 0, 20));
        assertBadRequest(() -> service.list(null, null, null, null, null, 1, 101));
        assertBadRequest(() -> service.list(0L, null, null, null, null, 1, 20));
        verifyNoInteractions(logs);
    }

    private static void assertBadRequest(Runnable action) {
        assertThatThrownBy(action::run).isInstanceOfSatisfying(BizException.class,
                ex -> assertThat(ex.errorCode()).isEqualTo(ErrorCode.BAD_REQUEST));
    }
}
