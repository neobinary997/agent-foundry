package com.agentfoundry.knowledge;

import com.agentfoundry.knowledge.storage.FileStorage;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class KnowledgeIndexWorkerTest {
    @Test
    void recoversOnceAndExcludesBusyBasesWhileOtherBaseRuns() throws InterruptedException {
        var jobs = mock(KnowledgeIndexMapper.class);
        var storage = mock(FileStorage.class);
        var started = new CountDownLatch(2);
        var release = new CountDownLatch(1);
        var finished = new CountDownLatch(2);
        var excluded = new CountDownLatch(1);
        var claimed = new AtomicInteger();
        when(jobs.claimAvailable(anyList())).thenAnswer(call -> {
            List<Long> busy = call.getArgument(0);
            int id = claimed.incrementAndGet();
            if (id == 2 && busy.equals(List.of(1L))) excluded.countDown();
            if (id > 2) return null;
            return new KnowledgeIndexJob(id, id, null, null, null, null, "file-" + id, null, null, null);
        });
        doAnswer(call -> {
            started.countDown();
            release.await(3, TimeUnit.SECONDS);
            return null;
        }).when(storage).delete(org.mockito.ArgumentMatchers.anyString());
        doAnswer(call -> {
            finished.countDown();
            return null;
        }).when(jobs).finishCleanup(org.mockito.ArgumentMatchers.anyLong());
        var worker = new KnowledgeIndexWorker(null, jobs, null, null, null, null, null, storage, null);
        try {
            worker.start();
            assertThat(started.await(2, TimeUnit.SECONDS)).isTrue();
            assertThat(excluded.getCount()).isZero();
            verify(jobs, times(1)).recover();
            release.countDown();
            assertThat(finished.await(2, TimeUnit.SECONDS)).isTrue();
        } finally {
            release.countDown();
            worker.stop();
        }
    }
}
