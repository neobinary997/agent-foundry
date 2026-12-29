package com.agentfoundry.runtime;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.gateway.LlmApiException;
import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class ModelAdmissionTest {
    @Test
    void saturatedEndpointRejectsWithoutConsumingOtherEndpointsOrLeakingCapacity() {
        var admission = new ModelAdmission(1, 0);
        var deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        try (var first = admission.acquire("one", deadline, CancellationToken.none());
             var second = admission.acquire("two", deadline, CancellationToken.none())) {
            assertThatThrownBy(() -> admission.acquire("one", deadline, CancellationToken.none()))
                    .isInstanceOf(LlmApiException.class).hasMessageContaining("队列已满");
        }
        try (var next = admission.acquire("one", deadline, CancellationToken.none())) {
            assertThat(next).isNotNull();
        }
        assertThatThrownBy(() -> new ModelAdmission(0, 1)).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void waitersRespectDeadlineCancellationAndEndpointIsolation() throws Exception {
        var admission = new ModelAdmission();
        var permits = new ArrayList<ModelAdmission.Permit>();
        var deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        for (int i = 0; i < ModelAdmission.MAX_ACTIVE; i++) {
            permits.add(admission.acquire("one", deadline, CancellationToken.none()));
        }
        var token = new CancellationToken();
        var waiting = new CountDownLatch(1);
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            var cancelled = pool.submit(() -> {
                waiting.countDown();
                return admission.acquire("one", deadline, token);
            });
            assertThat(waiting.await(1, TimeUnit.SECONDS)).isTrue();
            try (var other = admission.acquire("two", deadline, CancellationToken.none())) {
                assertThatThrownBy(() -> admission.acquire("one", System.nanoTime() + 1_000_000,
                        CancellationToken.none())).isInstanceOf(LlmApiException.class).hasMessageContaining("超时");
            }
            token.cancel();
            assertThatThrownBy(() -> cancelled.get(1, TimeUnit.SECONDS)).hasRootCauseMessage("请求已取消");
        } finally {
            permits.forEach(ModelAdmission.Permit::close);
        }
        try (var reused = admission.acquire("one", deadline, CancellationToken.none())) {
            assertThat(reused).isNotNull();
        }
    }
}
