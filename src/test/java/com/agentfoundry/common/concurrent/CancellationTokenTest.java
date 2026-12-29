package com.agentfoundry.common.concurrent;

import org.junit.jupiter.api.Test;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;

class CancellationTokenTest {
    @Test
    void simultaneousRegistrationAndCancellationDeliverExactlyOnce() throws Exception {
        for (int i = 0; i < 1000; i++) {
            var token = new CancellationToken();
            var calls = new AtomicInteger();
            var ready = new CountDownLatch(1);
            Thread worker = Thread.startVirtualThread(() -> {
                ready.countDown();
                token.onCancel(calls::incrementAndGet);
            });
            ready.await();
            token.cancel();
            worker.join();
            token.cancel();
            assertEquals(1, calls.get());
            assertEquals(0, token.listenerCount());
        }
    }
}
