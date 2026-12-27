package com.agentfoundry.admin.service;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import org.junit.jupiter.api.Test;

import java.util.concurrent.atomic.AtomicBoolean;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class OperationRegistryTest {

    @Test
    void cancelsOwnInFlightOperationAndTriggersListener() {
        var registry = new OperationRegistry();
        var fired = new AtomicBoolean(false);
        try (var reg = registry.register(10L, "op-test-123456")) {
            reg.token().onCancel(() -> fired.set(true));
            assertThat(registry.cancel(10L, "op-test-123456")).isTrue();
            assertThat(reg.token().isCancelled()).isTrue();
            assertThat(fired).isTrue();
        }
        assertThat(registry.cancel(10L, "op-test-123456")).isFalse();
    }

    @Test
    void isolatesOperationsByUser() {
        var registry = new OperationRegistry();
        try (var reg = registry.register(10L, "op-shared-1234")) {
            assertThat(registry.cancel(20L, "op-shared-1234")).isFalse();
            assertThat(reg.token().isCancelled()).isFalse();
        }
    }

    @Test
    void handlesCancelArrivingBeforeRegistration() {
        var registry = new OperationRegistry();
        assertThat(registry.cancel(10L, "op-early-12345")).isFalse();
        try (var reg = registry.register(10L, "op-early-12345")) {
            assertThat(reg.token().isCancelled()).isTrue();
        }
    }

    @Test
    void rejectsMalformedOperationId() {
        var registry = new OperationRegistry();
        assertThatThrownBy(() -> registry.register(10L, "../bad"))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.BAD_REQUEST);
    }
}
