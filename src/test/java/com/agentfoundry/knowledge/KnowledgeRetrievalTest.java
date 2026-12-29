package com.agentfoundry.knowledge;

import com.agentfoundry.knowledge.KnowledgeRetrievalMapper.Reference;
import com.agentfoundry.knowledge.KnowledgeRetrievalMapper.Source;
import com.agentfoundry.knowledge.KnowledgeRetrievalMapper.Target;
import com.agentfoundry.llm.EmbeddingService;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.ModelSummary;
import com.agentfoundry.runtime.api.CancellationToken;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CancellationException;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

class KnowledgeRetrievalTest {
    private final KnowledgeRetrievalMapper mapper = mock(KnowledgeRetrievalMapper.class);
    private final VectorStore store = mock(VectorStore.class);
    private final EmbeddingService embeddings = mock(EmbeddingService.class);
    private final LlmModelDirectory models = mock(LlmModelDirectory.class);
    private final AgentKnowledgeAccess access = mock(AgentKnowledgeAccess.class);
    private final KnowledgeRetrievalService service = new KnowledgeRetrievalService(mapper, store, embeddings, models, access);
    private final CancellationToken token = new CancellationToken();

    @Test
    void noScopeOrCancelledSkipsAllCalls() {
        assertThat(service.search(List.of(), "问题", 5, 0, 1000, token)).isEmpty();
        token.cancel();
        assertThatThrownBy(() -> service.search(List.of(1L), "问题", 5, 0, 1000, token))
                .isInstanceOf(CancellationException.class);
        verifyNoInteractions(mapper, store, embeddings);
    }

    @Test
    void embedsOncePerModelAndDiscardsReplacedMatches() {
        var ids = List.of(1L, 2L, 3L);
        when(mapper.targets(ids)).thenReturn(List.of(new Target(1, 11, 0),
                new Target(2, 11, 0), new Target(3, 22, 1)));
        when(models.findModelsByIds(List.of(11L, 22L))).thenReturn(Map.of(
                11L, embeddingModel(11L, 2),
                22L, embeddingModel(22L, 3)
        ));
        var barrier = new CyclicBarrier(2);
        when(embeddings.embed(any(Long.class), any(), any(), anyInt())).thenAnswer(call -> {
            barrier.await(2, TimeUnit.SECONDS);
            return List.of(call.getArgument(0).equals(11L) ? new float[]{0, 1} : new float[]{0, 1, 1});
        });
        var first = new VectorStore.Scope(1, 11, 2, 0, null);
        var second = new VectorStore.Scope(2, 11, 2, 0, null);
        var third = new VectorStore.Scope(3, 22, 3, 1, null);
        when(store.searchGroup(eq(List.of(first, second)), any(), eq(3), eq(0.3))).thenReturn(List.of(
                new VectorStore.Candidate(1, 99, 0.95), new VectorStore.Candidate(2, 2, 0.85),
                new VectorStore.Candidate(1, 1, 0.65)));
        when(store.searchGroup(eq(List.of(third)), any(), eq(3), eq(0.3)))
                .thenReturn(List.of(new VectorStore.Candidate(3, 3, 0.45)));
        when(mapper.sources(11, List.of(new Reference(1, 0, 99), new Reference(2, 0, 2), new Reference(1, 0, 1))))
                .thenReturn(List.of(new Source(1, "资料库", 1, "手册", 0, null, "第一份"),
                        new Source(2, "资料库", 2, "手册", 0, null, "第二份")));
        when(mapper.sources(22, List.of(new Reference(3, 1, 3))))
                .thenReturn(List.of(new Source(3, "资料库", 3, "手册", 0, null, "第三份")));
        var hits = service.search(ids, "问题", 3, 0.3, 1000, token);
        assertThat(hits).extracting(KnowledgeHit::documentId).containsExactly(2L, 3L, 1L);
        verify(embeddings).embed(eq(11L), eq(List.of("问题")), any(), anyInt());
        verify(embeddings).embed(eq(22L), eq(List.of("问题")), any(), anyInt());
        assertThat(token.isCancelled()).isFalse();
    }

    @Test
    void siblingFailureCancelsSlowEmbeddingWithoutCancellingParent() throws InterruptedException {
        when(mapper.targets(List.of(1L, 2L))).thenReturn(List.of(new Target(1, 11, 0), new Target(2, 22, 0)));
        when(models.findModelsByIds(List.of(11L, 22L))).thenReturn(Map.of(
                11L, embeddingModel(11L, 2), 22L, embeddingModel(22L, 3)));
        var started = new CountDownLatch(1);
        var cancelled = new CountDownLatch(1);
        when(embeddings.embed(eq(11L), any(), any(), anyInt())).thenAnswer(call -> {
            CancellationToken child = call.getArgument(2);
            child.onCancel(cancelled::countDown);
            started.countDown();
            cancelled.await(3, TimeUnit.SECONDS);
            return List.of(new float[]{0, 1});
        });
        when(embeddings.embed(eq(22L), any(), any(), anyInt())).thenAnswer(call -> {
            assertThat(started.await(2, TimeUnit.SECONDS)).isTrue();
            throw new IllegalStateException("向量模型不可用");
        });
        assertThatThrownBy(() -> service.search(List.of(1L, 2L), "问题", 3, 0.3, 1000, token))
                .isInstanceOf(IllegalStateException.class).hasMessage("向量模型不可用");
        assertThat(cancelled.await(2, TimeUnit.SECONDS)).isTrue();
        assertThat(token.isCancelled()).isFalse();
        verifyNoInteractions(store);
    }

    @ParameterizedTest
    @ValueSource(ints = {1, 2})
    void cancellationDoesNotWaitForBlockedVectorQueryOrReadLateResults(int modelsCount) throws Exception {
        var ids = modelsCount == 1 ? List.of(1L) : List.of(1L, 2L);
        var targets = ids.stream().map(id -> new Target(id, id, 0)).toList();
        when(mapper.targets(ids)).thenReturn(targets);
        when(models.findModelsByIds(ids)).thenReturn(Map.of(1L, embeddingModel(1L, 2), 2L, embeddingModel(2L, 2)));
        when(embeddings.embed(any(Long.class), any(), any(), anyInt())).thenReturn(List.of(new float[]{1, 0}));
        var started = new CountDownLatch(modelsCount);
        var release = new CountDownLatch(1);
        var exited = new CountDownLatch(modelsCount);
        when(store.searchGroup(any(), any(), anyInt(), eq(0.3))).thenAnswer(call -> {
            started.countDown();
            while (release.getCount() > 0) {
                try {
                    release.await(3, TimeUnit.SECONDS);
                } catch (InterruptedException ignored) {
                    // 模拟无法立即响应线程中断的 JDBC 驱动。
                }
            }
            exited.countDown();
            return List.of(new VectorStore.Candidate(1, 1, 0.95));
        });
        var result = new FutureTask<>(() -> service.search(ids, "问题", 3, 0.3, 1000, token));
        Thread.startVirtualThread(result);
        try {
            assertThat(started.await(2, TimeUnit.SECONDS)).isTrue();
            token.cancel();
            assertThatThrownBy(() -> result.get(1, TimeUnit.SECONDS))
                    .isInstanceOf(ExecutionException.class).hasCauseInstanceOf(CancellationException.class);
        } finally {
            release.countDown();
        }
        assertThat(exited.await(2, TimeUnit.SECONDS)).isTrue();
        verify(mapper, org.mockito.Mockito.never()).sources(org.mockito.ArgumentMatchers.anyLong(), any());
    }

    @Test
    void singleModelTimeoutBoundsBlockedVectorQuery() throws InterruptedException {
        var ids = List.of(1L);
        when(mapper.targets(ids)).thenReturn(List.of(new Target(1, 1, 0)));
        when(models.findModelsByIds(ids)).thenReturn(Map.of(1L, embeddingModel(1L, 2)));
        when(embeddings.embed(eq(1L), any(), any(), anyInt())).thenReturn(List.of(new float[]{1, 0}));
        var started = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        when(store.searchGroup(any(), any(), anyInt(), eq(0.3))).thenAnswer(call -> {
            started.countDown();
            try {
                release.await(3, TimeUnit.SECONDS);
            } catch (InterruptedException ignored) {
                // 超时后仍返回候选，检索服务应丢弃它。
            }
            return List.of(new VectorStore.Candidate(1, 1, 0.95));
        });
        var timed = new KnowledgeRetrievalService(mapper, store, embeddings, models, access,
                TimeUnit.MILLISECONDS.toNanos(300));
        var result = new FutureTask<>(() -> timed.search(ids, "问题", 3, 0.3, 1000, token));
        Thread.startVirtualThread(result);
        try {
            assertThat(started.await(2, TimeUnit.SECONDS)).isTrue();
            assertThatThrownBy(() -> result.get(1, TimeUnit.SECONDS))
                    .isInstanceOf(ExecutionException.class).hasRootCauseMessage("知识检索超时");
        } finally {
            release.countDown();
        }
        verify(mapper, org.mockito.Mockito.never()).sources(org.mockito.ArgumentMatchers.anyLong(), any());
    }

    @Test
    void agentSearchChecksAccessBeforeAndAfterVectorSearch() {
        when(access.filterActiveBoundBaseIds(7L, List.of(1L, 2L))).thenReturn(Set.of(1L));
        when(mapper.targets(List.of(1L))).thenReturn(List.of(new Target(1, 11, 0)));
        when(models.findModelsByIds(List.of(11L))).thenReturn(Map.of(11L, embeddingModel(11L, 2)));
        when(embeddings.embed(eq(11L), any(), any(), anyInt())).thenReturn(List.of(new float[]{0, 1}));
        var scope = new VectorStore.Scope(1, 11, 2, 0, null);
        when(store.searchGroup(eq(List.of(scope)), any(), eq(3), eq(0.3)))
                .thenReturn(List.of(new VectorStore.Candidate(1, 5, 0.9)));
        when(access.filterActiveBoundBaseIds(7L, List.of(1L))).thenReturn(Set.of());

        assertThat(service.searchForAgent(7L, List.of(1L, 2L), "问题", 3, 0.3, token)).isEmpty();
        verify(access).filterActiveBoundBaseIds(7L, List.of(1L, 2L));
        verify(access).filterActiveBoundBaseIds(7L, List.of(1L));
    }

    @Test
    void refillsMissingOrDuplicateHitsAndSkipsUnneededBodies() {
        when(mapper.targets(List.of(1L, 2L))).thenReturn(List.of(new Target(1, 11, 0), new Target(2, 11, 1)));
        when(models.findModelsByIds(List.of(11L))).thenReturn(Map.of(11L, embeddingModel(11L, 2)));
        when(embeddings.embed(eq(11L), any(), any(), anyInt())).thenReturn(List.of(new float[]{0, 1}));
        when(store.searchGroup(any(), any(), eq(2), eq(0.3))).thenReturn(List.of(
                new VectorStore.Candidate(1, 1, 0.9), new VectorStore.Candidate(2, 2, 0.8),
                new VectorStore.Candidate(1, 3, 0.7), new VectorStore.Candidate(2, 4, 0.6)));
        when(mapper.sources(11, List.of(new Reference(1, 0, 1), new Reference(2, 1, 2))))
                .thenReturn(List.of(new Source(2, "资料库", 2, "手册", 0, null, "第一份")));
        when(mapper.sources(11, List.of(new Reference(1, 0, 3), new Reference(2, 1, 4))))
                .thenReturn(List.of(new Source(3, "资料库", 1, "手册", 1, null, "第一份"),
                        new Source(4, "资料库", 2, "手册", 1, null, "第二份")));
        assertThat(service.search(List.of(1L, 2L), "问题", 2, 0.3, 1000, token))
                .extracting(KnowledgeHit::chunkId).containsExactly(2L, 4L);
        verify(embeddings).embed(eq(11L), any(), any(), anyInt());
    }

    private static ModelSummary embeddingModel(long id, int dim) {
        return new ModelSummary(id, 1L, "p", "OPENAI", true, "embed", "Embed", "EMBEDDING",
                4000, null, dim, 4000, false, false, true);
    }

    @Test
    void mergeDeduplicatesBeforeLimitingAndPreservesUnicode() {
        KnowledgeHit a = hit(1, "相同");
        KnowledgeHit b = hit(2, "相同");
        KnowledgeHit c = hit(3, "😀正文");
        assertThat(KnowledgeRetrievalService.merge(List.of(List.of(a, c), List.of(b)), 2, 3))
                .extracting(KnowledgeHit::content).containsExactly("相同", "😀");
        assertThat(KnowledgeRetrievalService.merge(List.of(List.of(a, c), List.of(b)), 1, 100))
                .containsExactly(a);
    }

    private KnowledgeHit hit(long id, String content) {
        return new KnowledgeHit(id, "测试", id, "手册", id, 0, null, content, 1);
    }
}
