package com.agentfoundry.knowledge.indexing;

import com.agentfoundry.admin.dto.SaveAgentRequest;
import com.agentfoundry.admin.dto.SaveKnowledgeBaseRequest;
import com.agentfoundry.admin.service.AgentAdminService;
import com.agentfoundry.admin.service.ChunkPreviewService;
import com.agentfoundry.admin.service.KnowledgeAdminService;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.knowledge.EmbeddingService;
import com.agentfoundry.knowledge.document.DocumentChunker;
import com.agentfoundry.knowledge.document.OfficeDocumentParser;
import com.agentfoundry.knowledge.document.UploadDocumentSource;
import com.agentfoundry.knowledge.retrieval.KnowledgeRetrievalService;
import com.agentfoundry.knowledge.storage.LocalFileStorage;
import com.agentfoundry.knowledge.store.PgVectorStore;
import com.agentfoundry.knowledge.store.VectorStore;
import com.agentfoundry.persistence.entity.AgentEntity;
import com.agentfoundry.persistence.entity.LlmModelEntity;
import com.agentfoundry.persistence.entity.LlmProviderEntity;
import com.agentfoundry.persistence.mapper.AgentMapper;
import com.agentfoundry.persistence.mapper.AgentMcpBindingMapper;
import com.agentfoundry.persistence.mapper.ChannelMapper;
import com.agentfoundry.persistence.mapper.KnowledgeIndexMapper;
import com.agentfoundry.persistence.mapper.KnowledgeMapper;
import com.agentfoundry.persistence.mapper.KnowledgeRetrievalMapper;
import com.agentfoundry.persistence.mapper.LlmModelMapper;
import com.agentfoundry.persistence.mapper.LlmProviderMapper;
import com.agentfoundry.persistence.mapper.McpServerMapper;
import com.agentfoundry.persistence.mapper.VectorMapper;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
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
import java.util.Collections;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.verify;

/** 仅在专用、可丢弃的本机 pgvector 测试库上运行。 */
@EnabledIfEnvironmentVariable(named = "TEST_PGVECTOR_URL", matches = "jdbc:postgresql://127[.]0[.]0[.]1:[0-9]+/knowledge_test")
class KnowledgePostgresTest {
    private SqlSessionTemplate db;
    private TransactionTemplate tx;
    private LlmModelMapper models;
    private KnowledgeMapper bases;
    private KnowledgeIndexMapper jobs;
    private PgVectorStore vectors;
    private EmbeddingService embeddings;
    private KnowledgeIndexWorker worker;
    private KnowledgeAdminService service;
    private KnowledgeRetrievalService retrieval;
    private ChunkPreviewService previews;

    @Test
    void agentKnowledgeModeSurvivesLegacyEditsWithoutReindexing() {
        tx.executeWithoutResult(status -> {
            status.setRollbackOnly();
            long provider = provider(db.getMapper(LlmProviderMapper.class));
            long base = service.save(null, request(model(models, provider, 2))).id();
            var chat = new LlmModelEntity();
            chat.setModelCode("chat");
            chat.setDisplayName("Chat");
            chat.setProviderId(provider);
            chat.setContextWindow(4000);
            chat.setSupportReasoning(false);
            chat.setSupportTools(true);
            chat.setEnabled(true);
            models.insert(chat);

            var agents = db.getMapper(AgentMapper.class);
            var admin = new AgentAdminService(agents, models, db.getMapper(AgentMcpBindingMapper.class),
                    db.getMapper(McpServerMapper.class), new tools.jackson.databind.ObjectMapper(),
                    db.getMapper(ChannelMapper.class), event -> {});
            var legacy = new SaveAgentRequest("助手", null, null, null, chat.getId(), "回答", null, null,
                    null, null, null, null, true, null, null, null, null, null, null);
            var created = admin.create(legacy);
            assertThat(created.knowledgeMode()).isEqualTo("AUTO");
            var tool = new SaveAgentRequest("助手", null, null, null, chat.getId(), "回答", null, null,
                    null, null, null, null, true, null, List.of(base), 3, 0.5, 2000, "TOOL");
            assertThat(admin.update(created.id(), tool).knowledgeMode()).isEqualTo("TOOL");
            var updated = admin.update(created.id(), legacy);
            assertThat(updated.knowledgeMode()).isEqualTo("TOOL");
            assertThat(updated.knowledgeBaseIds()).containsExactly(base);
            assertThat(agents.findById(created.id()).usesKnowledgeTool()).isTrue();
            assertThat(admin.list("助手", true).getFirst().knowledgeMode()).isEqualTo("TOOL");
            assertThat(jobs.hasWork(base)).isFalse();

            chat.setSupportTools(false);
            models.update(chat);
            assertThatThrownBy(() -> admin.update(created.id(), legacy))
                    .isInstanceOf(BizException.class).hasMessageContaining("工具调用");
        });
    }

    @BeforeEach
    void setUp(@TempDir Path files) throws Exception {
        var data = new DriverManagerDataSource(System.getenv("TEST_PGVECTOR_URL"),
                System.getenv("TEST_PGVECTOR_USER"), System.getenv("TEST_PGVECTOR_PASSWORD"));
        Flyway.configure().dataSource(data).locations("classpath:db/postgresql").load().migrate();
        var factory = new SqlSessionFactoryBean();
        factory.setDataSource(data);
        factory.setMapperLocations(new PathMatchingResourcePatternResolver().getResources("classpath:mapper/*.xml"));
        db = new SqlSessionTemplate(factory.getObject());
        tx = new TransactionTemplate(new DataSourceTransactionManager(data));
        models = db.getMapper(LlmModelMapper.class);
        bases = db.getMapper(KnowledgeMapper.class);
        jobs = db.getMapper(KnowledgeIndexMapper.class);
        var store = new LocalFileStorage(files);
        vectors = new PgVectorStore(db.getMapper(VectorMapper.class));
        embeddings = mock(EmbeddingService.class);
        retrieval = new KnowledgeRetrievalService(db.getMapper(KnowledgeRetrievalMapper.class), vectors, embeddings);
        var uploads = new UploadDocumentSource(store, new OfficeDocumentParser());
        var chunker = new DocumentChunker();
        worker = new KnowledgeIndexWorker(bases, jobs, models, uploads, chunker, embeddings, vectors, store, tx);
        previews = new ChunkPreviewService(bases, models, uploads, chunker, new tools.jackson.databind.ObjectMapper());
        service = new KnowledgeAdminService(bases, jobs, models, store, vectors, retrieval, tx);
    }

    @Test
    void toolChecksEnabledBindingsBeforeEmbeddingAndAgainWhenReadingSources() {
        tx.executeWithoutResult(status -> {
            status.setRollbackOnly();
            var agents = db.getMapper(AgentMapper.class);
            var agent = new AgentEntity();
            agent.setName("检索权限测试");
            agent.setSystemPrompt("测试");
            agent.setRuntimeType("NATIVE");
            agent.setKnowledgeMode("TOOL");
            agent.setEnabled(true);
            agent.setMaxSteps(5);
            agent.setRunTimeoutSeconds(120);
            agent.setHistoryWindowSize(20);
            agent.setToolResultMaxChars(8000);
            agents.insert(agent);
            long id = agent.getId();
            long model = model(models, provider(db.getMapper(LlmProviderMapper.class)), 2);
            long base = service.save(null, request(model)).id();
            var ids = List.of(base);
            var token = CancellationToken.none();
            assertThat(retrieval.searchForAgent(id, ids, "未绑定", 5, 0, token)).isEmpty();
            agents.insertKnowledgeBindings(id, ids);
            service.toggle(base, false);
            assertThat(retrieval.searchForAgent(id, ids, "已停用", 5, 0, token)).isEmpty();
            service.toggle(base, true);
            assertThat(retrieval.searchForAgent(id, List.of(base + 1), "本轮未绑定", 5, 0, token)).isEmpty();
            verifyNoInteractions(embeddings);

            var vector = List.of(new float[]{1, 0});
            when(embeddings.embed(eq(model), anyList(), any(), anyInt())).thenReturn(vector);
            service.upload(base, new MockMultipartFile("file", "手册.txt", "text/plain",
                    "资料".getBytes(StandardCharsets.UTF_8)));
            worker.process(jobs.claim());
            assertThat(retrieval.searchForAgent(id, ids, "已绑定", 5, 0, token)).hasSize(1);
            when(embeddings.embed(eq(model), eq(List.of("途中解绑")), any(), anyInt())).thenAnswer(call -> {
                agents.deleteKnowledgeBindings(id);
                return vector;
            });
            assertThat(retrieval.searchForAgent(id, ids, "途中解绑", 5, 0, token)).isEmpty();
        });
    }

    @ParameterizedTest
    @ValueSource(strings = {"FIXED", "RECURSIVE", "MARKDOWN"})
    void previewMatchesStoredChunksAndEmbeddingInputs(String strategy) {
        tx.executeWithoutResult(status -> {
            status.setRollbackOnly();
            long provider = provider(db.getMapper(LlmProviderMapper.class));
            long model = model(models, provider, 2);
            long base = service.save(null, request(model, strategy, Map.of())).id();
            var file = new MockMultipartFile("file", "样例.md", "text/markdown",
                    ("# 申请流程\n" + "请按规定填写申请。".repeat(32) + "\n## 审核\n请等待回复。").getBytes(StandardCharsets.UTF_8));
            String config = """
                    {"chunkStrategy":"%s","chunkSize":200,"chunkOverlap":10,"embeddingModelId":%d}
                    """.formatted(strategy, model);
            var preview = previews.preview(base, null, file, config, 1, 100);
            assertThat(preview.total()).isBetween(2, 16);
            assertThat(service.documents(base)).isEmpty();
            assertThat(jobs.hasWork(base)).isFalse();
            verifyNoInteractions(embeddings);
            var doc = service.upload(base, file, previews.verifyUpload(file, preview.previewToken()));
            var texts = preview.items().stream().map(item -> item.content()).toList();
            when(embeddings.embed(eq(model), eq(texts), any(), anyInt()))
                    .thenReturn(Collections.nCopies(texts.size(), new float[]{1, 0}));
            worker.process(jobs.claim());
            var stored = service.chunks(base, doc.id(), 1, 100);
            assertThat(stored.items()).zipSatisfy(preview.items(), (actual, expected) -> {
                assertThat(actual.chunkIndex()).isEqualTo(expected.chunkIndex());
                assertThat(actual.content()).isEqualTo(expected.content());
                assertThat(actual.location()).isEqualTo(expected.location());
            });
            assertThat(previews.preview(base, doc.id(), null, config, 1, 100).items()).isEqualTo(preview.items());
            verify(embeddings).embed(eq(model), eq(texts), any(), anyInt());
        });
    }

    @Test
    void uploadPublishRebuildRecoverAndDelete() {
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
            var created = service.save(null, request(first));
            assertThat(created.chunkStrategy()).isEqualTo("RECURSIVE");
            assertThat(created.chunkConfig()).isEqualTo(Map.of("separatorPreset", "DEFAULT"));
            long base = created.id();
            var fixed = service.save(base, request(first, "FIXED", Map.of()));
            assertThat(fixed.chunkStrategy()).isEqualTo("FIXED");
            assertThat(fixed.chunkConfig()).isEmpty();
            assertThat(jobs.hasWork(base)).isFalse();
            var preset = Map.<String, Object>of("separatorPreset", "PARAGRAPH");
            service.save(base, request(first, "RECURSIVE", preset));
            assertThat(service.save(base, request(first)).chunkConfig()).isEqualTo(preset);
            assertThat(jobs.hasWork(base)).isFalse();
            var doc = service.upload(base, new MockMultipartFile("file", "手册.md", "text/plain",
                    "保留正文".getBytes(StandardCharsets.UTF_8)));
            assertThat(doc.status()).isEqualTo("PENDING");
            assertThat(bases.previewSource(base, doc.id()).fileName()).isEqualTo("手册.md");
            assertThat(bases.previewSource(base + 1, doc.id())).isNull();
            var claimed = jobs.claim();
            assertThat(claimed.chunkingConfig().options()).isEqualTo(preset);
            assertThat(claimed.maxInputTokens()).isEqualTo(4000);
            // 队列中途修改模型上限，新配置不应改变待恢复任务的分片边界。
            var currentModel = models.findById(first);
            currentModel.setContextWindow(6);
            models.update(currentModel);
            jobs.recover();
            var recovered = jobs.claim();
            assertThat(recovered).isEqualTo(claimed);
            worker.process(recovered);
            currentModel.setContextWindow(4000);
            models.update(currentModel);
            service.save(base, request(first, "RECURSIVE", preset));
            assertThat(jobs.hasWork(base)).isFalse();
            assertThat(service.documents(base).getFirst().status()).isEqualTo("READY");
            var staleConfig = new SaveKnowledgeBaseRequest("文档库", null, first, 200, 10, true, "FIXED", Map.of(),
                    service.get(base).updatedAt(), 0L);
            assertThatThrownBy(() -> service.save(base, staleConfig)).isInstanceOf(BizException.class)
                    .hasMessageContaining("文档数量已变化");
            assertThat(jobs.hasWork(base)).isFalse();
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

            var markdown = request(second, "MARKDOWN", Map.of("headingLevel", 2));
            var rebuilding = service.save(base, markdown);
            assertThat(rebuilding.pendingModelId()).isEqualTo(second);
            assertThat(rebuilding.chunkStrategy()).isEqualTo("RECURSIVE");
            assertThat(models.countKnowledgeReferences(second)).isEqualTo(1);
            worker.process(jobs.claim());
            assertThat(service.get(base).embeddingModelId()).isEqualTo(first);
            assertThat(service.get(base).chunkConfig()).isEqualTo(preset);
            assertThat(service.get(base).lastError()).doesNotContain("private");
            assertThat(service.search(base, "原文", 5, 0).getFirst().documentName()).isEqualTo("手册.md");
            service.save(base, markdown);
            worker.process(jobs.claim());
            assertThat(service.get(base).embeddingModelId()).isEqualTo(second);
            assertThat(service.get(base).chunkStrategy()).isEqualTo("MARKDOWN");
            assertThat(service.save(base, request(second)).chunkConfig()).isEqualTo(Map.of("headingLevel", 2));
            assertThat(jobs.hasWork(base)).isFalse();
            service.save(base, request(second, "MARKDOWN", Map.of()));
            assertThat(jobs.hasWork(base)).isTrue();
            worker.process(jobs.claim());
            assertThat(service.get(base).chunkConfig()).isEqualTo(Map.of("headingLevel", 6));
            service.save(base, request(second, "MARKDOWN", Map.of("headingLevel", 6)));
            assertThat(jobs.hasWork(base)).isFalse();
            assertThat(service.search(base, "新版本", 5, 1)).hasSize(1);
            assertThat(vectors.search(scope, query, 5, -1)).isEmpty();

            service.retry(base, doc.id());
            var stale = jobs.claim();
            assertThat(stale.chunkStrategy()).isEqualTo("MARKDOWN");
            assertThat(stale.chunkingConfig().options()).isEqualTo(Map.of("headingLevel", 6));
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
        return request(modelId, null, null);
    }

    private SaveKnowledgeBaseRequest request(long modelId, String strategy, Map<String, Object> options) {
        return new SaveKnowledgeBaseRequest("文档库", null, modelId, 200, 10, true, strategy, options, null, null);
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
