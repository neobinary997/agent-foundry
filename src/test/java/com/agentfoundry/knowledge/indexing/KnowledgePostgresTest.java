package com.agentfoundry.knowledge.indexing;

import com.agentfoundry.admin.dto.SaveKnowledgeBaseRequest;
import com.agentfoundry.admin.service.KnowledgeAdminService;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.knowledge.EmbeddingService;
import com.agentfoundry.knowledge.document.DocumentChunker;
import com.agentfoundry.knowledge.document.OfficeDocumentParser;
import com.agentfoundry.knowledge.document.UploadDocumentSource;
import com.agentfoundry.knowledge.retrieval.KnowledgeRetrievalService;
import com.agentfoundry.knowledge.storage.LocalFileStorage;
import com.agentfoundry.knowledge.store.PgVectorStore;
import com.agentfoundry.knowledge.store.VectorStore;
import com.agentfoundry.persistence.entity.LlmModelEntity;
import com.agentfoundry.persistence.entity.LlmProviderEntity;
import com.agentfoundry.persistence.mapper.KnowledgeIndexMapper;
import com.agentfoundry.persistence.mapper.KnowledgeMapper;
import com.agentfoundry.persistence.mapper.KnowledgeRetrievalMapper;
import com.agentfoundry.persistence.mapper.LlmModelMapper;
import com.agentfoundry.persistence.mapper.LlmProviderMapper;
import com.agentfoundry.persistence.mapper.VectorMapper;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.junit.jupiter.api.io.TempDir;
import org.mybatis.spring.SqlSessionFactoryBean;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.core.io.support.PathMatchingResourcePatternResolver;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.transaction.support.TransactionTemplate;

import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/** 仅在专用、可丢弃的本机 pgvector 测试库上运行。 */
@EnabledIfEnvironmentVariable(named = "TEST_PGVECTOR_URL", matches = "jdbc:postgresql://127[.]0[.]0[.]1:[0-9]+/knowledge_test")
class KnowledgePostgresTest {
    @Test
    void uploadPublishRebuildRecoverAndDelete(@TempDir Path files) throws Exception {
        var data = new DriverManagerDataSource(System.getenv("TEST_PGVECTOR_URL"),
                System.getenv("TEST_PGVECTOR_USER"), System.getenv("TEST_PGVECTOR_PASSWORD"));
        Flyway.configure().dataSource(data).locations("classpath:db/postgresql").load().migrate();
        var factory = new SqlSessionFactoryBean();
        factory.setDataSource(data);
        factory.setMapperLocations(new PathMatchingResourcePatternResolver().getResources("classpath:mapper/*.xml"));
        var db = new SqlSessionTemplate(factory.getObject());
        var tx = new TransactionTemplate(new DataSourceTransactionManager(data));
        var models = db.getMapper(LlmModelMapper.class);
        var bases = db.getMapper(KnowledgeMapper.class);
        var jobs = db.getMapper(KnowledgeIndexMapper.class);
        var store = new LocalFileStorage(files);
        var vectors = new PgVectorStore(db.getMapper(VectorMapper.class));
        var embeddings = mock(EmbeddingService.class);
        var retrieval = new KnowledgeRetrievalService(db.getMapper(KnowledgeRetrievalMapper.class), vectors, embeddings);
        var worker = new KnowledgeIndexWorker(bases, jobs, models, new UploadDocumentSource(store, new OfficeDocumentParser()),
                new DocumentChunker(), embeddings, vectors, store, tx);
        var service = new KnowledgeAdminService(bases, jobs, models, store, vectors, retrieval, tx);
        tx.executeWithoutResult(status -> {
            status.setRollbackOnly();
            long provider = provider(db.getMapper(LlmProviderMapper.class));
            long first = model(models, provider, 2);
            long second = model(models, provider, 3);
            float[] query = {1, 0};
            when(embeddings.embed(eq(first), anyList(), any(), anyInt())).thenReturn(List.of(query));
            when(embeddings.embed(eq(second), anyList(), any(), anyInt()))
                    .thenThrow(new IllegalStateException("private"))
                    .thenReturn(List.of(new float[]{0, 1, 0}));
            long base = service.save(null, request(first)).id();
            var doc = service.upload(base, new MockMultipartFile("file", "手册.md", "text/plain",
                    "保留正文".getBytes(StandardCharsets.UTF_8)));
            assertThat(doc.status()).isEqualTo("PENDING");
            var claimed = jobs.claim();
            jobs.recover();
            var recovered = jobs.claim();
            assertThat(recovered.id()).isEqualTo(claimed.id());
            worker.process(recovered);
            assertThat(service.documents(base).getFirst().status()).isEqualTo("READY");
            var chunk = service.chunks(base, doc.id(), 1, 10).items().getFirst();
            assertThat(chunk.content()).isEqualTo("保留正文");
            var scope = new VectorStore.Scope(base, first, 2, 0, doc.id());
            for (int i = 0; i < 2; i++) {
                vectors.upsert(base, doc.id(), recovered.id(), first,
                        List.of(new VectorStore.Point(chunk.id(), new float[]{0, 1})));
            }
            assertThat(vectors.search(scope, query, 5, 0.01)).isEmpty();
            assertThat(vectors.search(scope, query, 5, 0)).hasSize(1);
            assertThat(vectors.search(new VectorStore.Scope(base + 1, first, 2, 0, null), query, 5, -1)).isEmpty();
            assertThat(vectors.search(new VectorStore.Scope(base, first, 3, 0, null), new float[]{1, 0, 0}, 5, -1)).isEmpty();

            service.save(base, request(second));
            assertThat(models.countKnowledgeReferences(second)).isEqualTo(1);
            worker.process(jobs.claim());
            assertThat(service.get(base).embeddingModelId()).isEqualTo(first);
            assertThat(service.get(base).lastError()).doesNotContain("private");
            assertThat(service.search(base, "原文", 5, 0).getFirst().documentName()).isEqualTo("手册.md");
            service.save(base, request(second));
            worker.process(jobs.claim());
            assertThat(service.get(base).embeddingModelId()).isEqualTo(second);
            assertThat(service.search(base, "新版本", 5, 1)).hasSize(1);
            assertThat(vectors.search(scope, query, 5, -1)).isEmpty();

            service.retry(base, doc.id());
            var stale = jobs.claim();
            service.deleteDocument(base, doc.id());
            worker.process(stale);
            assertThat(service.search(base, "原文", 5, -1)).isEmpty();
            assertThatThrownBy(() -> service.chunks(base, doc.id(), 1, 10)).isInstanceOf(BizException.class);
            assertThat(jobs.claim().storageKey()).isNotBlank();
            service.delete(base);
            assertThat(service.list(null, null)).isEmpty();
        });
    }

    private SaveKnowledgeBaseRequest request(long modelId) {
        return new SaveKnowledgeBaseRequest("文档库", null, modelId, 200, 10, true);
    }

    private long provider(LlmProviderMapper mapper) {
        var provider = new LlmProviderEntity();
        provider.setBaseUrl("https://example.invalid");
        provider.setName("Mock");
        provider.setProtocol("OPENAI");
        provider.setApiKeyEncrypted("unused");
        provider.setApiKeyMasked("***");
        provider.setTimeoutSeconds(10);
        provider.setEnabled(true);
        mapper.insert(provider);
        return provider.getId();
    }

    private long model(LlmModelMapper mapper, long provider, int dimension) {
        var model = new LlmModelEntity();
        model.setModelType("EMBEDDING");
        model.setModelCode("embed-" + dimension);
        model.setDisplayName(model.getModelCode());
        model.setEmbeddingDimension(dimension);
        model.setProviderId(provider);
        model.setContextWindow(4000);
        model.setSupportReasoning(false);
        model.setSupportTools(false);
        model.setEnabled(true);
        mapper.insert(model);
        return model.getId();
    }
}
