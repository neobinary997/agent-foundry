package com.agentfoundry.knowledge;

import com.agentfoundry.agent.AgentAdminService;
import com.agentfoundry.skill.SkillAdminService;
import com.agentfoundry.skill.SkillAdminService.Input;
import com.agentfoundry.skill.SkillAdminService.Save;
import com.agentfoundry.skill.SkillDirectory;
import com.agentfoundry.agent.AgentDirectory;
import com.agentfoundry.agent.AgentMcpBindingItem;
import com.agentfoundry.channel.ChannelAdminService;
import com.agentfoundry.channel.SaveChannelRequest;
import com.agentfoundry.agent.SaveAgentRequest;
import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.knowledge.storage.FileStorage;
import com.agentfoundry.knowledge.storage.LocalFileStorage;
import com.agentfoundry.llm.CreateProviderRequest;
import com.agentfoundry.llm.EmbeddingService;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.ModelAdminService;
import com.agentfoundry.llm.ProviderAdminService;
import com.agentfoundry.llm.SaveModelRequest;
import com.agentfoundry.mcp.McpClientManager;
import com.agentfoundry.mcp.McpServerAdminService;
import com.agentfoundry.mcp.McpToolDescriptor;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.SaveMcpServerRequest;
import com.agentfoundry.model.EmbeddingClient;
import com.agentfoundry.model.LlmClientRegistry;
import com.agentfoundry.operation.OperationRegistry;
import com.agentfoundry.runtime.api.CancellationToken;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.mybatis.spring.SqlSessionFactoryBean;
import org.mybatis.spring.SqlSessionTemplate;
import org.mybatis.spring.annotation.MapperScan;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.ComponentScan;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.FilterType;
import org.springframework.core.io.support.PathMatchingResourcePatternResolver;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.context.support.TestPropertySourceUtils;
import org.springframework.transaction.support.TransactionTemplate;

import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/** 仅在专用、可丢弃的本机 pgvector 测试库上运行。 */
@EnabledIfEnvironmentVariable(named = "TEST_PGVECTOR_URL", matches = "jdbc:postgresql://127[.]0[.]0[.]1:[0-9]+/knowledge_test")
class KnowledgePostgresTest {
    private AnnotationConfigApplicationContext app;
    private SqlSessionTemplate db;
    private TransactionTemplate tx;
    private ProviderAdminService providerAdmin;
    private ModelAdminService modelAdmin;
    private LlmModelDirectory models;
    private AgentAdminService agentAdmin;
    private AgentDirectory agentDirectory;
    private KnowledgeMapper bases;
    private KnowledgeIndexMapper jobs;
    private PgVectorStore vectors;
    private EmbeddingService embeddings;
    private KnowledgeIndexWorker worker;
    private KnowledgeAdminService service;
    private KnowledgeRetrievalService retrieval;
    private ChunkPreviewService previews;

    @Test
    void skillVersionsFollowRunSnapshotButAuthorizationIsCheckedForEveryRead() {
        tx.executeWithoutResult(status -> {
            status.setRollbackOnly();
            var skills = app.getBean(SkillAdminService.class);
            var directory = app.getBean(SkillDirectory.class);
            String md = "---\nname: weekly-report\ndescription: 周报\n---\n按格式输出";
            String path = "references/guide.md";
            var created = skills.save(null, new Save(md, List.of(new Input(path, "旧内容")), true, null, null));
            long id = created.id();
            long chat = modelAdmin.create(new SaveModelRequest(provider(), "chat", "Chat", 4000, null,
                    true, false, true, "CHAT", null, null)).id();
            var agents = List.of("甲", "乙").stream().map(name -> agentAdmin.create(new SaveAgentRequest(
                    name, null, "NATIVE", null, chat, "回答", null, null, 5, null, null, null, true,
                    null, null, null, null, null, null, List.of(id))).id()).toList();
            long agent = agents.getFirst();
            assertThat(skills.bindingCount(id)).isEqualTo(2);
            assertThat(skills.list("周报", true)).hasSize(1);
            var pinned = agentDirectory.findRuntimeSpec(agent).orElseThrow().skills().getFirst();
            assertThat(directory.load(agent, pinned).paths()).containsExactly(path);
            assertThat(directory.read(-1, pinned, path)).isNull();
            assertThat(directory.read(agent, pinned, "../guide.md")).isNull();
            var update = new Save(md + "新版", List.of(new Input(path, "新内容")), true, 1, true);
            assertThat(skills.save(id, update).version()).isEqualTo(2);
            assertThatThrownBy(() -> skills.save(id, update)).isInstanceOf(BizException.class);
            assertThat(directory.read(agent, pinned, path)).isEqualTo("旧内容");
            var current = agentDirectory.findRuntimeSpec(agent).orElseThrow().skills().getFirst();
            assertThat(directory.load(agent, current).body()).endsWith("新版");
            assertThat(directory.read(agent, current, path)).isEqualTo("新内容");
            assertThat(skills.export(id).bytes()).isNotEmpty();
            assertThatThrownBy(() -> skills.toggle(id, false, 1)).isInstanceOf(BizException.class);
            skills.toggle(id, false, 2);
            var stale = new Save(md, List.of(), true, 2, true);
            assertThatThrownBy(() -> skills.save(id, stale)).isInstanceOf(BizException.class);
            assertThat(directory.read(agent, pinned, path)).isNull();
            assertThat(directory.load(agent, current)).isNull();
            assertThat(agentDirectory.findRuntimeSpec(agent).orElseThrow().skills()).isEmpty();
            assertThat(agentAdmin.getById(agent).skillIds()).containsExactly(id);
            skills.toggle(id, true, 2);
            agentAdmin.update(agent, new SaveAgentRequest("甲", null, null, null, chat, "回答", null,
                    null, 5, null, null, null, true, null, null, null, null, null, null, List.of()));
            assertThat(directory.read(agent, pinned, path)).isNull();
            assertThat(skills.bindingCount(id)).isEqualTo(1);
            skills.delete(id);
            assertThat(agentAdmin.getById(agents.getLast()).skillIds()).isEmpty();
            assertThat(directory.load(agents.getLast(), current)).isNull();
        });
    }

    @Test
    void deletingSharedResourcesDetachesOnlyTheirBindingsForTheNextRun() {
        tx.executeWithoutResult(status -> {
            status.setRollbackOnly();
            var servers = app.getBean(McpServerAdminService.class);
            var channels = app.getBean(ChannelAdminService.class);
            long provider = provider();
            long base = service.save(null, request(model(provider, 2))).id();
            long chat = modelAdmin.create(new SaveModelRequest(provider, "chat", "Chat", 4000, null,
                    true, false, true, "CHAT", null, null)).id();
            long shared = servers.create(new SaveMcpServerRequest("shared", null, "SSE", "https://example.test/sse",
                    null, false, null, 30, true)).id();
            long keep = servers.create(new SaveMcpServerRequest("keep", null, "SSE", "https://example.test/keep",
                    null, false, null, 30, true)).id();
            var tools = List.of(new AgentMcpBindingItem(shared, null), new AgentMcpBindingItem(keep, List.of("read")));
            var agents = List.of("甲", "乙").stream().map(name -> agentAdmin.create(new SaveAgentRequest(
                    name, null, "NATIVE", null, chat, "回答", null, null, null, null, null, null, true,
                    tools, List.of(base), 3, 0.5, 2000, "TOOL", null)).id()).toList();
            assertThat(servers.bindingCount(shared)).isEqualTo(2);
            service.toggle(base, false);
            assertThat(agentDirectory.findRuntimeSpec(agents.getFirst()).orElseThrow().usesKnowledgeTool()).isFalse();
            service.toggle(base, true);
            assertThat(agentDirectory.findRuntimeSpec(agents.getFirst()).orElseThrow().usesKnowledgeTool()).isTrue();
            var router = app.getBean(McpToolRouter.class);
            when(app.getBean(McpClientManager.class).syncTools(any(), any()))
                    .thenReturn(List.of(new McpToolDescriptor("read", "查询", Map.of())));
            servers.syncTools(shared);
            String historical = "mcp_" + shared + "__read";
            var before = agentDirectory.findRuntimeSpec(agents.getFirst()).orElseThrow();
            var available = router.resolveTools(before.mcpBindings(), Set.of(historical), true);
            assertThat(available.registry().resolve(historical)).isPresent();
            assertThat(available.unavailable()).isEmpty();
            servers.delete(shared);
            service.delete(base);
            for (long id : agents) {
                var spec = agentDirectory.findRuntimeSpec(id).orElseThrow();
                var after = router.resolveTools(spec.mcpBindings(), Set.of(historical), true);
                assertThat(after.registry().resolve(historical)).isEmpty();
                assertThat(after.unavailable()).containsEntry(historical, McpToolRouter.Unavailable.SERVER_MISSING);
                assertThat(spec.mcpBindings()).singleElement().satisfies(binding -> {
                    assertThat(binding.mcpServerId()).isEqualTo(keep);
                    assertThat(binding.allowedTools()).containsExactly("read");
                });
                assertThat(agentAdmin.getById(id).knowledgeBaseIds()).isEmpty();
                assertThat(spec.knowledgeMode()).isEqualTo("TOOL");
                assertThat(spec.usesKnowledgeTool()).isFalse();
            }
            assertThatThrownBy(() -> agentAdmin.updateMcpBindings(agents.getFirst(), tools))
                    .isInstanceOf(BizException.class);
            for (long id : agents) {
                channels.create(new SaveChannelRequest("渠道" + id, "FEISHU", id, "app" + id, "secret", true,
                        SaveChannelRequest.PendingAction.REPLAY));
            }
            assertThat(agentAdmin.bindingCount(agents.getFirst())).isOne();
            agentAdmin.delete(agents.getFirst());
            assertThat(servers.bindingCount(keep)).isOne();
            assertThat(channels.list(null, true)).hasSize(2).extracting(c -> c.agentId())
                    .containsExactlyInAnyOrder(null, agents.getLast());
        });
    }

    @Test
    void agentKnowledgeModeSurvivesLegacyEditsWithoutReindexing() {
        tx.executeWithoutResult(status -> {
            status.setRollbackOnly();
            long provider = provider();
            long base = service.save(null, request(model(provider, 2))).id();
            long chatId = modelAdmin.create(new SaveModelRequest(provider, "chat", "Chat", 4000, null,
                    true, false, true, "CHAT", null, null)).id();

            var legacy = new SaveAgentRequest("助手", null, null, null, chatId, "回答", null, null,
                    null, null, null, null, true, null, null, null, null, null, null, null);
            var created = agentAdmin.create(legacy);
            assertThat(created.knowledgeMode()).isEqualTo("AUTO");
            var tool = new SaveAgentRequest("助手", null, null, null, chatId, "回答", null, null,
                    null, null, null, null, true, null, List.of(base), 3, 0.5, 2000, "TOOL", null);
            assertThat(agentAdmin.update(created.id(), tool).knowledgeMode()).isEqualTo("TOOL");
            var updated = agentAdmin.update(created.id(), legacy);
            assertThat(updated.knowledgeMode()).isEqualTo("TOOL");
            assertThat(updated.knowledgeBaseIds()).containsExactly(base);
            assertThat(agentDirectory.findRuntimeSpec(created.id()).orElseThrow().usesKnowledgeTool()).isTrue();
            assertThat(agentAdmin.list("助手", true).getFirst().knowledgeMode()).isEqualTo("TOOL");
            assertThat(jobs.hasWork(base)).isFalse();

            modelAdmin.update(chatId, new SaveModelRequest(provider, "chat", "Chat", 4000, null,
                    false, false, true, "CHAT", null, null));
            assertThatThrownBy(() -> agentAdmin.update(created.id(), legacy))
                    .isInstanceOf(BizException.class).hasMessageContaining("工具调用");
        });
    }

    @Configuration
    @ComponentScan(
            basePackages = {"com.agentfoundry.skill", "com.agentfoundry.llm", "com.agentfoundry.agent", "com.agentfoundry.knowledge"},
            excludeFilters = @ComponentScan.Filter(type = FilterType.ASSIGNABLE_TYPE,
                    classes = {LocalFileStorage.class, EmbeddingService.class})
    )
    @ComponentScan(basePackages = {"com.agentfoundry.mcp", "com.agentfoundry.channel"}, useDefaultFilters = false,
            includeFilters = @ComponentScan.Filter(type = FilterType.REGEX,
                    pattern = ".*[.](DefaultMcpServerDirectory|McpServerAdminService|McpToolRouter|ChannelAdminService|ChannelAgentBindings)"))
    @MapperScan(basePackages = {"com.agentfoundry.skill", "com.agentfoundry.llm", "com.agentfoundry.agent", "com.agentfoundry.knowledge",
            "com.agentfoundry.mcp", "com.agentfoundry.channel"},
            annotationClass = org.apache.ibatis.annotations.Mapper.class)
    static class TestContextConfig {
        @Bean CryptoService crypto() { return new CryptoService("0123456789abcdef0123456789abcdef"); }
        @Bean tools.jackson.databind.ObjectMapper json() { return new tools.jackson.databind.ObjectMapper(); }
        @Bean LlmClientRegistry clients() { return new LlmClientRegistry(List.of()); }
        @Bean EmbeddingClient embeddingClient() { return mock(EmbeddingClient.class); }
        @Bean McpClientManager clientsForTools() { return mock(McpClientManager.class); }
        @Bean OperationRegistry operationRegistry() { return new OperationRegistry(); }
    }

    @BeforeEach
    void setUp(@TempDir Path files) throws Exception {
        var data = new DriverManagerDataSource(System.getenv("TEST_PGVECTOR_URL"),
                System.getenv("TEST_PGVECTOR_USER"), System.getenv("TEST_PGVECTOR_PASSWORD"));
        Flyway.configure().dataSource(data).locations("classpath:db/postgresql").load().migrate();
        var factory = new SqlSessionFactoryBean();
        factory.setDataSource(data);
        factory.setMapperLocations(new PathMatchingResourcePatternResolver().getResources("classpath:mapper/*.xml"));
        var sqlSessionFactory = factory.getObject();
        db = new SqlSessionTemplate(sqlSessionFactory);
        tx = new TransactionTemplate(new DataSourceTransactionManager(data));
        var store = new LocalFileStorage(files);
        embeddings = mock(EmbeddingService.class);
        app = new AnnotationConfigApplicationContext();
        TestPropertySourceUtils.addInlinedPropertiesToEnvironment(app,
                "runtime.model-max-active=2", "runtime.model-max-waiting=2");
        app.registerBean(org.apache.ibatis.session.SqlSessionFactory.class, () -> sqlSessionFactory);
        app.registerBean(TransactionTemplate.class, () -> tx);
        app.registerBean(FileStorage.class, () -> store);
        app.registerBean(EmbeddingService.class, () -> embeddings);
        app.register(TestContextConfig.class);
        app.refresh();
        providerAdmin = app.getBean(ProviderAdminService.class);
        modelAdmin = app.getBean(ModelAdminService.class);
        models = app.getBean(LlmModelDirectory.class);
        agentAdmin = app.getBean(AgentAdminService.class);
        agentDirectory = app.getBean(AgentDirectory.class);
        bases = app.getBean(KnowledgeMapper.class);
        jobs = app.getBean(KnowledgeIndexMapper.class);
        vectors = app.getBean(PgVectorStore.class);
        retrieval = app.getBean(KnowledgeRetrievalService.class);
        worker = app.getBean(KnowledgeIndexWorker.class);
        previews = app.getBean(ChunkPreviewService.class);
        service = app.getBean(KnowledgeAdminService.class);
    }

    @AfterEach
    void tearDown() {
        if (app != null) app.close();
    }

    @Test
    void groupedSearchPreservesPerBaseLimitVersionScopeAndTieOrdering() {
        tx.executeWithoutResult(status -> {
            status.setRollbackOnly();
            long model = model(provider(), 2);
            long first = service.save(null, request(model)).id();
            long second = service.save(null, new SaveKnowledgeBaseRequest("另一库", null, model,
                    200, 10, true, "FIXED", Map.of(), null, null)).id();
            when(embeddings.embed(eq(model), anyList(), any(), anyInt())).thenReturn(List.of(new float[]{1, 0}));
            for (long base : List.of(first, first, second)) {
                var file = new MockMultipartFile("file", "手册.txt", "text/plain",
                        ("资料" + base).getBytes(StandardCharsets.UTF_8));
                service.upload(base, file);
                worker.process(jobs.claim());
            }
            var one = new VectorStore.Scope(first, model, 2, 0, null);
            var two = new VectorStore.Scope(second, model, 2, 0, null);
            float[] query = {1, 0};
            var expected = vectors.search(one, query, 1, 1).getFirst();
            var other = vectors.search(two, query, 1, 1).getFirst();
            assertThat(vectors.searchGroup(List.of(two, one), query, 1, 1)).containsExactly(
                    new VectorStore.Candidate(first, expected.chunkId(), 1),
                    new VectorStore.Candidate(second, other.chunkId(), 1));
            var stale = new VectorStore.Scope(first, model, 2, 999, null);
            assertThat(vectors.searchGroup(List.of(stale, two), query, 1, 1))
                    .extracting(VectorStore.Candidate::baseId).containsExactly(second);
            var doc = service.documents(first, 1, 1).items().getFirst();
            service.retry(first, doc.id());
            var staged = jobs.claim();
            vectors.upsert(first, doc.id(), staged.id(), model,
                    List.of(new VectorStore.Point(Long.MAX_VALUE, new float[]{1, 0, 1})));
            assertThat(vectors.searchGroup(List.of(one, two), query, 5, 1)).hasSize(3);
            service.toggle(first, false);
            assertThat(vectors.searchGroup(List.of(one, two), query, 5, 1))
                    .extracting(VectorStore.Candidate::baseId).containsExactly(second);
        });
    }

    @Test
    void paginatesDocumentsAndWatchesOnlyRequestedJobsWithinBase() {
        tx.executeWithoutResult(status -> {
            status.setRollbackOnly();
            long model = model(provider(), 2);
            long base = service.save(null, request(model)).id();
            var file = new MockMultipartFile("file", "手册.txt", "text/plain", "正文".getBytes(StandardCharsets.UTF_8));
            var first = service.upload(base, file);
            var second = service.upload(base, file);
            var page = service.documents(base, 2, 1);
            assertThat(page.total()).isEqualTo(2);
            assertThat(page.items()).containsExactly(first);
            assertThat(service.documents(base, 1, 1).items()).containsExactly(second);
            var progress = service.progress(base, List.of(first.jobId()));
            assertThat(progress.state().busy()).isTrue();
            assertThat(progress.tasks()).extracting(KnowledgeProgress.Task::id).containsExactly(first.jobId());
            assertThat(service.progress(base, List.of()).tasks()).isEmpty();
            assertThatThrownBy(() -> service.progress(base, Collections.nCopies(101, first.jobId())))
                    .isInstanceOf(BizException.class);
            var claimed = jobs.claim();
            assertThat(claimed.id()).isEqualTo(first.jobId());
            assertThat(jobs.claimAvailable(List.of(base))).isNull();
            jobs.progress(claimed.id(), 42);
            assertThat(service.progress(base, List.of(first.jobId())).tasks().getFirst().progress()).isEqualTo(42);
            jobs.requeue(claimed.id());
            assertThat(service.progress(base, List.of(first.jobId())).tasks().getFirst().status()).isEqualTo("PENDING");
        });
    }

    @Test
    void toolChecksEnabledBindingsBeforeEmbeddingAndAgainWhenReadingSources() {
        long provider = provider();
        try {
            long chatId = modelAdmin.create(new SaveModelRequest(provider, "chat-tool", "ChatTool", 4000, null,
                    true, false, true, "CHAT", null, null)).id();
            long model = model(provider, 2);
            long base = service.save(null, request(model)).id();
            committedBase = base;
            long id = agentAdmin.create(new SaveAgentRequest("检索权限测试", null, "NATIVE", null, chatId, "测试",
                    null, null, 5, 120, 8000, 20, true, null, List.of(), 5, 0.3, 6000, "TOOL", null)).id();
            committedAgent = id;
            var ids = List.of(base);
            var token = CancellationToken.none();
            assertThat(retrieval.searchForAgent(id, ids, "未绑定", 5, 0, token)).isEmpty();
            agentAdmin.update(id, new SaveAgentRequest("检索权限测试", null, "NATIVE", null, chatId, "测试",
                    null, null, 5, 120, 8000, 20, true, null, ids, 5, 0.3, 6000, "TOOL", null));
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
                agentAdmin.update(id, new SaveAgentRequest("检索权限测试", null, "NATIVE", null, chatId, "测试",
                        null, null, 5, 120, 8000, 20, true, null, List.of(), 5, 0.3, 6000, "TOOL", null));
                return vector;
            });
            assertThat(retrieval.searchForAgent(id, ids, "途中解绑", 5, 0, token)).isEmpty();
        } finally {
            cleanCommittedFixtures(provider);
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"FIXED", "RECURSIVE", "MARKDOWN"})
    void previewMatchesStoredChunksAndEmbeddingInputs(String strategy) {
        tx.executeWithoutResult(status -> {
            status.setRollbackOnly();
            long provider = provider();
            long model = model(provider, 2);
            long base = service.save(null, request(model, strategy, Map.of())).id();
            var file = new MockMultipartFile("file", "样例.md", "text/markdown",
                    ("# 申请流程\n" + "请按规定填写申请。".repeat(32) + "\n## 审核\n请等待回复。").getBytes(StandardCharsets.UTF_8));
            String config = """
                    {"chunkStrategy":"%s","chunkSize":200,"chunkOverlap":10,"embeddingModelId":%d}
                    """.formatted(strategy, model);
            var preview = previews.preview(base, null, file, config, 1, 100);
            assertThat(preview.total()).isBetween(2, 16);
            assertThat(service.documents(base, 1, 20).items()).isEmpty();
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
        long provider = provider();
        try {
            long first = model(provider, 2);
            long second = model(provider, 3);
            float[] query = {1, 0};
            when(embeddings.embed(eq(first), anyList(), any(), anyInt())).thenReturn(List.of(query));
            when(embeddings.embed(eq(second), anyList(), any(), anyInt()))
                    .thenThrow(new IllegalStateException("private"))
                    .thenReturn(List.of(new float[]{0, 1, 0}));
            var created = service.save(null, request(first));
            assertThat(created.chunkStrategy()).isEqualTo("RECURSIVE");
            assertThat(created.chunkConfig()).isEqualTo(Map.of("separatorPreset", "DEFAULT"));
            long base = created.id();
            committedBase = base;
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
            modelAdmin.update(first, new SaveModelRequest(provider, "embed-2", "embed-2", null, null,
                    false, false, true, "EMBEDDING", 2, 6));
            jobs.recover();
            var recovered = jobs.claim();
            assertThat(recovered).isEqualTo(claimed);
            worker.process(recovered);
            modelAdmin.update(first, new SaveModelRequest(provider, "embed-2", "embed-2", null, null,
                    false, false, true, "EMBEDDING", 2, 4000));
            service.save(base, request(first, "RECURSIVE", preset));
            assertThat(jobs.hasWork(base)).isFalse();
            assertThat(service.documents(base, 1, 20).items().getFirst().status()).isEqualTo("READY");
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
            assertThat(bases.countModelReferences(second)).isEqualTo(1);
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
            var cleanup = jobs.claim();
            assertThat(cleanup.storageKey()).isNotBlank();
            jobs.finishCleanup(cleanup.id());
            service.delete(base);

            assertThat(service.list(null, null)).isEmpty();
        } finally {
            cleanCommittedFixtures(provider);
        }
    }

    private Long committedBase;
    private Long committedAgent;

    // 异步检索使用独立连接，必须读取已提交的数据。仅清理由当前测试创建的记录。
    private void cleanCommittedFixtures(long provider) {
        if (committedAgent != null) agentAdmin.delete(committedAgent);
        if (committedBase != null && bases.base(committedBase, false) != null) {
            service.delete(committedBase);
            var cleanup = jobs.claim();
            if (cleanup != null) jobs.finishCleanup(cleanup.id());
        }
        for (var model : modelAdmin.list(provider, null, null, null)) modelAdmin.delete(model.id());
        providerAdmin.delete(provider);
    }

    private SaveKnowledgeBaseRequest request(long modelId) {
        return request(modelId, null, null);
    }

    private SaveKnowledgeBaseRequest request(long modelId, String strategy, Map<String, Object> options) {
        return new SaveKnowledgeBaseRequest("文档库", null, modelId, 200, 10, true, strategy, options, null, null);
    }

    private long provider() {
        return providerAdmin.create(new CreateProviderRequest("Mock", "OPENAI", "https://example.invalid",
                "sk-unused", null, 10, true, null)).id();
    }

    private long model(long provider, int dimension) {
        return modelAdmin.create(new SaveModelRequest(provider, "embed-" + dimension, "embed-" + dimension,
                null, null, false, false, true, "EMBEDDING", dimension, 4000)).id();
    }
}
