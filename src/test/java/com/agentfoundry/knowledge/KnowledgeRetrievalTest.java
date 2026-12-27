package com.agentfoundry.knowledge;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.knowledge.KnowledgeRetrievalMapper.Source;
import com.agentfoundry.knowledge.KnowledgeRetrievalMapper.Target;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.ModelSummary;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CancellationException;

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
        when(embeddings.embed(eq(11L), any(), eq(token), anyInt())).thenReturn(List.of(new float[]{0, 1}));
        when(embeddings.embed(eq(22L), any(), eq(token), anyInt())).thenReturn(List.of(new float[]{0, 1, 1}));
        stub(new VectorStore.Scope(1, 11, 2, 0, null), 1, 0.65, "第一份");
        stub(new VectorStore.Scope(2, 11, 2, 0, null), 2, 0.85, "第二份");
        stub(new VectorStore.Scope(3, 22, 3, 1, null), 3, 0.45, "第三份");
        var hits = service.search(ids, "问题", 3, 0.3, 1000, token);
        assertThat(hits).extracting(KnowledgeHit::documentId).containsExactly(2L, 3L, 1L);
        verify(embeddings).embed(eq(11L), eq(List.of("问题")), eq(token), anyInt());
        verify(embeddings).embed(eq(22L), eq(List.of("问题")), eq(token), anyInt());
    }

    @Test
    void agentSearchChecksAccessBeforeAndAfterVectorSearch() {
        when(access.filterActiveBoundBaseIds(7L, List.of(1L, 2L))).thenReturn(Set.of(1L));
        when(mapper.targets(List.of(1L))).thenReturn(List.of(new Target(1, 11, 0)));
        when(models.findModelsByIds(List.of(11L))).thenReturn(Map.of(11L, embeddingModel(11L, 2)));
        when(embeddings.embed(eq(11L), any(), eq(token), anyInt())).thenReturn(List.of(new float[]{0, 1}));
        var scope = new VectorStore.Scope(1, 11, 2, 0, null);
        when(store.search(eq(scope), any(), eq(3), eq(0.3))).thenReturn(List.of(new VectorStore.Match(5, 0.9)));
        when(access.filterActiveBoundBaseIds(7L, List.of(1L))).thenReturn(Set.of());

        assertThat(service.searchForAgent(7L, List.of(1L, 2L), "问题", 3, 0.3, token)).isEmpty();
        verify(access).filterActiveBoundBaseIds(7L, List.of(1L, 2L));
        verify(access).filterActiveBoundBaseIds(7L, List.of(1L));
    }

    private void stub(VectorStore.Scope scope, long id, double score, String text) {
        when(store.search(eq(scope), any(), eq(3), eq(0.3)))
                .thenReturn(List.of(new VectorStore.Match(99, 0.95), new VectorStore.Match(id, score)));
        when(mapper.sources(scope, List.of(99L, id)))
                .thenReturn(List.of(new Source(id, "资料库", id, "手册", 0, null, text)));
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
