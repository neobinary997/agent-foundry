package com.agentfoundry.auth;

import com.agentfoundry.agent.AgentAdminController;
import com.agentfoundry.agent.AgentAdminService;
import com.agentfoundry.skill.SkillAdminController;
import com.agentfoundry.skill.SkillAdminService;
import com.agentfoundry.mcp.McpServerAdminController;
import com.agentfoundry.mcp.McpServerAdminService;
import com.agentfoundry.operation.OperationRegistry;
import com.agentfoundry.agent.AgentDirectory;
import com.agentfoundry.agent.AgentRuntimeSpec;
import com.agentfoundry.assembly.AgentRunner;
import com.agentfoundry.assembly.RunContextBuilder;
import com.agentfoundry.common.api.RequestIdFilter;
import com.agentfoundry.common.concurrent.KeyedSerialExecutor;
import com.agentfoundry.common.exception.GlobalExceptionHandler;
import com.agentfoundry.config.WebCorsConfig;
import com.agentfoundry.llm.ChatModelFactory;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.playground.PlaygroundController;
import com.agentfoundry.playground.PlaygroundService;
import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.session.AgentRunAdminService;
import com.agentfoundry.session.ChannelExistenceLookup;
import com.agentfoundry.session.ChatType;
import com.agentfoundry.session.SessionContextLoader;
import jakarta.servlet.Filter;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.mybatis.spring.SqlSessionFactoryBean;
import org.mybatis.spring.annotation.MapperScan;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.context.annotation.*;
import org.springframework.core.io.support.PathMatchingResourcePatternResolver;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabaseBuilder;
import org.springframework.jdbc.datasource.embedded.EmbeddedDatabaseType;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.mock.web.MockHttpSession;
import org.springframework.security.config.annotation.web.configuration.EnableWebSecurity;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.test.context.junit.jupiter.web.SpringJUnitWebConfig;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.transaction.annotation.EnableTransactionManagement;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.context.WebApplicationContext;
import org.springframework.web.servlet.config.annotation.EnableWebMvc;
import tools.jackson.databind.ObjectMapper;

import java.time.Clock;
import java.time.Duration;
import java.util.List;
import javax.sql.DataSource;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.contains;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.not;
import static org.hamcrest.Matchers.nullValue;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@SpringJUnitWebConfig(ConsoleAccessTest.Config.class)
class ConsoleAccessTest {
    @Configuration
    @EnableWebMvc
    @EnableWebSecurity
    @EnableTransactionManagement
    @MapperScan(basePackages = "com.agentfoundry", annotationClass = org.apache.ibatis.annotations.Mapper.class)
    @ComponentScan("com.agentfoundry.session")
    @Import({AuthSecurityConfig.class, WebCorsConfig.class, GlobalExceptionHandler.class, AuthController.class,
            AccountAuthentication.class, LoginEvents.class, PasswordCodec.class, UserAdminController.class,
            UserAdminService.class, LoginLogAdminController.class, LoginLogAdminService.class, LoginLogListener.class,
            LoginLogWriter.class, PlaygroundController.class, PlaygroundService.class,
            SkillAdminController.class, AgentAdminController.class, McpServerAdminController.class})
    static class Config {
        @Bean DataSource dataSource() {
            return new EmbeddedDatabaseBuilder().setType(EmbeddedDatabaseType.H2)
                    .setName("consoleAccess;MODE=PostgreSQL;DATABASE_TO_LOWER=TRUE").addScript("console-fixture.sql").build();
        }
        @Bean DataSourceTransactionManager transactions(DataSource db) { return new DataSourceTransactionManager(db); }
        @Bean SqlSessionFactory sqlSessionFactory(DataSource db) throws Exception {
            var factory = new SqlSessionFactoryBean();
            factory.setDataSource(db);
            factory.setMapperLocations(new PathMatchingResourcePatternResolver().getResources("classpath:mapper/*.xml"));
            return factory.getObject();
        }
        @Bean ObjectMapper json() { return new ObjectMapper(); }
        @Bean LoginSessions sessions(Clock clock) {
            return new LoginSessions(clock, Duration.ofHours(2), Duration.ofHours(24));
        }
        @Bean SkillAdminService skills() { return mock(SkillAdminService.class); }
        @Bean AgentAdminService agentAdmin() { return mock(AgentAdminService.class); }
        @Bean McpServerAdminService mcpAdmin() { return mock(McpServerAdminService.class); }
        @Bean OperationRegistry operations() { return new OperationRegistry(); }
        @Bean @Primary AgentDirectory testAgents() { return mock(AgentDirectory.class); }
        @Bean @Primary LlmModelDirectory models() { return mock(LlmModelDirectory.class); }
        @Bean ChannelExistenceLookup channelExistenceLookup(DataSource db) {
            var jdbc = new org.springframework.jdbc.core.JdbcTemplate(db);
            return () -> jdbc.queryForList("SELECT id FROM channel", Long.class);
        }
        @Bean @Primary KeyedSerialExecutor queue() { return mock(KeyedSerialExecutor.class); }
        @Bean AgentRunner runner(AgentDirectory agents, LlmModelDirectory models) {
            return new AgentRunner(agents, models, mock(ChatModelFactory.class), mock(RunContextBuilder.class));
        }
    }

    @Autowired WebApplicationContext context;
    @Autowired LoginSessions sessions;
    @Autowired SysUserMapper users;
    @Autowired AccountAuthentication accounts;
    @Autowired DataSourceTransactionManager transactions;
    @Autowired PasswordCodec passwords;
    @Autowired AgentDirectory agents;
    @Autowired LlmModelDirectory models;
    @Autowired AgentRunAdminService runAdminService;
    @Autowired SessionContextLoader sessionContextLoader;
    @Autowired KeyedSerialExecutor queue;
    @Autowired ObjectMapper json;
    private MockMvc mvc;

    @BeforeEach
    void setup() {
        clearInvocations(queue);
        mvc = MockMvcBuilders.webAppContextSetup(context)
                .addFilters(new RequestIdFilter(), context.getBean("springSecurityFilterChain", Filter.class)).build();
    }

    private MockHttpSession signedIn(long id, String role) {
        var request = new MockHttpServletRequest();
        var user = new CurrentUser(id, "user" + id, "示例" + id, role, false);
        try {
            sessions.signIn(user, sessions.revision(), request, new MockHttpServletResponse());
            return (MockHttpSession) request.getSession();
        } finally {
            SecurityContextHolder.clearContext();
        }
    }

    private MockHttpServletRequestBuilder write(MockHttpSession client, MockHttpServletRequestBuilder request)
            throws Exception {
        var response = mvc.perform(get("/api/auth/csrf").session(client)).andExpect(status().isOk())
                .andReturn().getResponse();
        String token = json.readTree(response.getContentAsByteArray()).at("/data/token").asString();
        return request.session(client).header("X-CSRF-TOKEN", token).contentType("application/json");
    }

    @Test
    void knowledgeDocumentsRequireLoginAndCsrfAndUnknownActionsAreDenied() throws Exception {
        String docs = "/api/admin/knowledge-bases/12/documents";
        mvc.perform(get(docs)).andExpect(status().isUnauthorized());
        var admin = signedIn(20, "ADMIN");
        String preview = "/api/admin/knowledge-bases/12/preview";
        mvc.perform(multipart(preview).file("file", new byte[]{1}).session(admin))
                .andExpect(status().isForbidden()).andExpect(jsonPath("$.code").value("CSRF_INVALID"));
        mvc.perform(get(preview).session(admin)).andExpect(status().isForbidden());
        mvc.perform(multipart(docs).file("file", new byte[]{1}).session(admin))
                .andExpect(status().isForbidden()).andExpect(jsonPath("$.code").value("CSRF_INVALID"));
        mvc.perform(write(admin, post(docs + "/1/unknown"))).andExpect(status().isForbidden());
    }

    @Test
    void displayNameChangesAreVisibleWhenRestoringIdentity() throws Exception {
        var root = new SysUserEntity();
        root.setUsername("profile-test");
        root.setDisplayName("原名称");
        root.setRole("SUPER_ADMIN");
        root.setEnabled(true);
        root.setMustChangePassword(false);
        root.setPasswordHash(passwords.encode("profile test placeholder"));
        users.insert(root);
        var client = new MockHttpSession();
        mvc.perform(write(client, post("/api/auth/login"))
                        .content("{\"username\":\"profile-test\",\"password\":\"profile test placeholder\"}"))
                .andExpect(status().isOk());
        mvc.perform(write(client, put("/api/admin/users/" + root.getId()))
                        .content("{\"displayName\":\"新名称\",\"role\":\"SUPER_ADMIN\"}"))
                .andExpect(status().isOk());
        mvc.perform(get("/api/auth/me").session(client)).andExpect(status().isOk())
                .andExpect(jsonPath("$.data.displayName").value("新名称"))
                .andExpect(jsonPath("$.data.role").value("SUPER_ADMIN"))
                .andExpect(jsonPath("$.data.mustChangePassword").value(false));
    }

    @Test
    void accountChangesRevokeOldSessionsAndKeepASuperAdmin() throws Exception {
        var root = new SysUserEntity();
        root.setUsername("root");
        root.setDisplayName("管理员");
        root.setRole("SUPER_ADMIN");
        root.setEnabled(true);
        root.setMustChangePassword(false);
        root.setPasswordHash(passwords.encode("root test placeholder"));
        users.insert(root);
        var client = signedIn(root.getId(), "SUPER_ADMIN");
        String path = "/api/admin/users";
        String create = """
                {"username":" Alice ","displayName":"示例","role":"ADMIN","temporaryPassword":"sample temporary input"}
                """;
        mvc.perform(write(signedIn(8, "ADMIN"), post(path)).content(create)).andExpect(status().isForbidden());
        mvc.perform(write(client, post(path)).content(create)).andExpect(status().isOk())
                .andExpect(jsonPath("$.data.username").value("alice"))
                .andExpect(jsonPath("$.data.mustChangePassword").value(true))
                .andExpect(content().string(not(containsString("sample temporary input"))));
        mvc.perform(write(client, post(path)).content(create)).andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value("USERNAME_EXISTS"));
        mvc.perform(get(path).param("keyword", "示例").param("enabled", "true").param("role", "ADMIN").session(client))
                .andExpect(jsonPath("$.data.total").value(1)).andExpect(jsonPath("$.data.items[0].passwordHash").doesNotExist());
        var target = users.findByUsername("alice");
        String account = path + "/" + target.getId();
        String self = path + "/" + root.getId();
        mvc.perform(write(client, patch(self + "/enabled")).content("{\"enabled\":false}"))
                .andExpect(status().isConflict()).andExpect(jsonPath("$.code").value("SELF_DISABLE_FORBIDDEN"));
        mvc.perform(write(client, put(self)).content("{\"displayName\":\"示例\",\"role\":\"ADMIN\"}"))
                .andExpect(status().isConflict()).andExpect(jsonPath("$.code").value("LAST_SUPER_ADMIN"));
        var old = signedIn(target.getId(), "ADMIN");
        mvc.perform(write(client, put(account)).content("{\"displayName\":\"修改\",\"role\":\"SUPER_ADMIN\"}"))
                .andExpect(status().isOk());
        mvc.perform(get("/api/auth/me").session(old)).andExpect(status().isUnauthorized());
        var promoted = signedIn(target.getId(), "SUPER_ADMIN");
        for (boolean enabled : List.of(false, true)) {
            mvc.perform(write(client, patch(account + "/enabled")).content("{\"enabled\":" + enabled + "}"))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.data.enabled").value(enabled));
        }
        mvc.perform(get("/api/auth/me").session(promoted)).andExpect(status().isUnauthorized());
        var beforeReset = signedIn(target.getId(), "SUPER_ADMIN");
        mvc.perform(write(client, post(account + "/reset-password"))
                        .content("{\"temporaryPassword\":\"replacement sample input\"}")).andExpect(status().isOk());
        mvc.perform(get("/api/auth/me").session(beforeReset)).andExpect(status().isUnauthorized());
        var fresh = new MockHttpSession();
        mvc.perform(write(fresh, post("/api/auth/login"))
                        .content("{\"username\":\"alice\",\"password\":\"replacement sample input\"}"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.mustChangePassword").value(true));
        mvc.perform(get(path).session(fresh)).andExpect(status().isForbidden())
                .andExpect(jsonPath("$.code").value("PASSWORD_CHANGE_REQUIRED"));
        mvc.perform(write(fresh, post("/api/auth/logout"))).andExpect(status().isOk());
        mvc.perform(get("/api/admin/login-logs").session(client).param("userId", target.getId().toString()))
                .andExpect(jsonPath("$.data.total").value(2))
                .andExpect(jsonPath("$.data.items[*].eventType", contains("LOGOUT", "LOGIN")));
    }

    @Test
    void failedLoginAuditSurvivesAccountRollback() throws Exception {
        var user = new SysUserEntity();
        user.setUsername("rollback");
        user.setDisplayName("事务测试");
        user.setRole("ADMIN");
        user.setEnabled(true);
        user.setMustChangePassword(false);
        user.setPasswordHash(passwords.encode("example test input"));
        users.insert(user);
        new TransactionTemplate(transactions).executeWithoutResult(tx -> {
            var result = accounts.login("rollback", "invalid", "127.0.0.1");
            assertThat(result.reasonCode()).isEqualTo("BAD_CREDENTIALS");
            tx.setRollbackOnly();
        });
        assertThat(users.findById(user.getId()).getFailedLoginCount()).isZero();
        mvc.perform(get("/api/admin/login-logs").session(signedIn(8, "SUPER_ADMIN")).param("username", "rollback"))
                .andExpect(jsonPath("$.data.total").value(1))
                .andExpect(jsonPath("$.data.items[0].reasonCode").value("BAD_CREDENTIALS"));
    }

    @Test
    void failedAndLimitedLoginsAreRecordedOnceAndFilteredBeforePagination() throws Exception {
        var anonymous = new MockHttpSession();
        for (int i = 1; i <= 6; i++) {
            mvc.perform(write(anonymous, post("/api/auth/login"))
                            .header("X-Forwarded-For", "192.0.2.10")
                            .content("{\"username\":\"Unknown\",\"password\":\"placeholder\"}"))
                    .andExpect(status().is(i < 5 ? 401 : 429));
        }
        String path = "/api/admin/login-logs";
        mvc.perform(get(path).session(signedIn(7, "ADMIN"))).andExpect(status().isForbidden());
        var root = signedIn(8, "SUPER_ADMIN");
        mvc.perform(get(path).session(root).param("username", " Unknown ").param("pageSize", "2"))
                .andExpect(jsonPath("$.data.total").value(6))
                .andExpect(jsonPath("$.data.items[*].reasonCode", contains("RATE_LIMITED", "LIMIT_REACHED")))
                .andExpect(jsonPath("$.data.items[0].sourceIp").value("127.0.0.1"))
                .andExpect(content().string(not(containsString("placeholder"))));
        mvc.perform(get(path).session(root).param("username", "unknown").param("result", "FAILURE")
                        .param("from", "2020-01-01T00:00:00Z").param("to", "2100-01-01T00:00:00Z"))
                .andExpect(jsonPath("$.data.total").value(4));
        mvc.perform(get(path).session(root).param("page", "untrusted-input"))
                .andExpect(status().isBadRequest()).andExpect(content().string(not(containsString("untrusted-input"))));
    }

    @Test
    void skillsRequireAdminAndCsrfAndCannotExecuteFiles() throws Exception {
        String base = "/api/admin/skills";
        var admin = signedIn(7, "ADMIN");
        mvc.perform(get(base + "/3/export")).andExpect(status().isUnauthorized());
        mvc.perform(get(base).session(admin)).andExpect(status().isOk());
        mvc.perform(multipart(base + "/import").file("file", new byte[]{1}).session(admin))
                .andExpect(status().isForbidden()).andExpect(jsonPath("$.code").value("CSRF_INVALID"));
        mvc.perform(write(admin, post(base + "/3/execute"))).andExpect(status().isForbidden());
        mvc.perform(write(admin, post(base)).content("{}")).andExpect(status().isBadRequest());
        mvc.perform(write(admin, patch(base + "/3/enabled")).content("{\"enabled\":true,\"version\":1}")).andExpect(status().isOk());
    }

    @Test
    void bindingCountsRequireConsoleAccess() throws Exception {
        var admin = signedIn(7, "ADMIN");
        for (String resource : List.of("agents", "mcp-servers", "skills")) {
            String path = "/api/admin/" + resource + "/3/binding-count";
            mvc.perform(get(path)).andExpect(status().isUnauthorized());
            mvc.perform(get(path).session(admin)).andExpect(status().isOk()).andExpect(jsonPath("$.data").value(0));
        }
    }

    @Test
    void bothRolesOnlySeeTheirOwnSessionsAndRunsIncludingAfterDeletion() throws Exception {
        var mine = signedIn(7, "ADMIN");
        var other = signedIn(8, "SUPER_ADMIN");
        String path = "/api/playground/sessions";
        for (var client : List.of(mine, other)) {
            String own = client == mine ? "mine" : "other";
            String foreign = client == mine ? "other" : "mine";
            mvc.perform(get(path).session(client).param("agentId", "3").param("ownerUserId", "8"))
                    .andExpect(jsonPath("$.data.length()").value(1)).andExpect(jsonPath("$.data[0].sessionKey")
                            .value("PLAYGROUND:3:" + own));
            mvc.perform(get(path + "/PLAYGROUND:3:" + own + "/messages").session(client))
                    .andExpect(jsonPath("$.data.items.length()").value(1)).andExpect(jsonPath("$.data.items[0].content").value(own));
            for (String suffix : List.of(foreign, "legacy", "missing", "conflict")) {
                String key = "PLAYGROUND:3:" + suffix;
                mvc.perform(get(path + "/" + key + "/messages").session(client)).andExpect(status().isNotFound());
                mvc.perform(write(client, delete(path + "/" + key + "/messages"))).andExpect(status().isNotFound());
                mvc.perform(write(client, delete(path + "/" + key))).andExpect(status().isNotFound());
                mvc.perform(write(client, post("/api/playground/chat/stream")).accept("text/event-stream")
                                .content("{\"agentId\":3,\"sessionKey\":\"" + key + "\",\"message\":\"test\"}"))
                        .andExpect(status().isNotFound()).andExpect(request().asyncNotStarted())
                        .andExpect(jsonPath("$.code").value("NOT_FOUND"));
            }
            mvc.perform(get("/api/admin/runs").session(client).param("agentId", "3").param("pageSize", "1"))
                    .andExpect(jsonPath("$.data.total").value(client == mine ? 3 : 2))
                    .andExpect(jsonPath("$.data.items.length()").value(1));
            long foreignRun = client == mine ? 11 : 10;
            for (long id : List.of(foreignRun, 12L, 14L, 15L, 16L, 17L)) {
                mvc.perform(get("/api/admin/runs/" + id).session(client)).andExpect(status().isNotFound());
                mvc.perform(write(client, post("/api/playground/runs/" + id + "/cancel")))
                        .andExpect(status().isNotFound());
            }
            mvc.perform(get("/api/admin/runs/13").session(client)).andExpect(status().isOk());
            mvc.perform(write(client, post("/api/playground/runs/13/cancel"))).andExpect(status().isNotFound());
        }
        verifyNoInteractions(queue);
        assertThat(sessionContextLoader.loadHistory(1L, 20, ChatType.PLAYGROUND, 7L))
                .extracting(m -> m.content()).containsExactly("mine");
        mvc.perform(get("/api/admin/runs/10").session(mine)).andExpect(jsonPath("$.data.messages.length()").value(1))
                .andExpect(jsonPath("$.data.run.triggerPreview").value("mine"));
        mvc.perform(get("/api/admin/runs/18").session(mine)).andExpect(jsonPath("$.data.run.triggerPreview").isEmpty());
        mvc.perform(write(mine, delete(path + "/PLAYGROUND:3:mine"))).andExpect(status().isConflict());
        mvc.perform(get("/api/admin/runs/14").session(other)).andExpect(status().isNotFound());
        mvc.perform(get(path + "/PLAYGROUND:3:mine/messages").session(mine))
                .andExpect(jsonPath("$.data.items[0].content").value("mine"));
        mvc.perform(write(mine, delete(path + "/PLAYGROUND:4:removable"))).andExpect(status().isOk());
        mvc.perform(get("/api/admin/runs").session(mine).param("sourceType", "PLAYGROUND").param("agentId", "4"))
                .andExpect(jsonPath("$.data.total").value(1)).andExpect(jsonPath("$.data.items[0].id").value(19));
        mvc.perform(get("/api/admin/runs/19").session(mine)).andExpect(jsonPath("$.data.messages").isEmpty());
        mvc.perform(get("/api/admin/runs/19").session(other)).andExpect(status().isNotFound());
        assertThat(runAdminService.getDetail(19L, 7L).run().sourceType()).isEqualTo("PLAYGROUND");
    }

    @Test
    @Transactional
    void historyReplaysMcpPairsAndCompletedAnswersWhileRunDetailsKeepAllSteps() {
        var jdbc = new JdbcTemplate(transactions.getDataSource());
        jdbc.update("""
                INSERT INTO chat_session(id, session_key, source_type, owner_user_id, agent_id)
                VALUES (850, 'PLAYGROUND:85:replay', 'PLAYGROUND', 85, 85)
                """);
        jdbc.update("""
                INSERT INTO agent_run(id, session_id, agent_id, owner_user_id, status) VALUES
                (851, 850, 85, 85, 'COMPLETED'), (852, 850, 85, 85, 'FAILED'),
                (853, 850, 85, 85, 'MAX_STEPS_EXCEEDED'), (854, 850, 85, 86, 'COMPLETED')
                """);
        var call = new ToolCall("call-1", "mcp_1__order", "{\"orderId\":1001}");
        jdbc.update("""
                INSERT INTO chat_message(id, session_id, run_id, role, content, reasoning_content,
                                         tool_calls_json, tool_call_id, tool_name) VALUES
                (860, 850, 851, 'USER', '查订单', NULL, NULL, NULL, NULL),
                (861, 850, 851, 'ASSISTANT', '正在查询', '中间推理', ?, NULL, NULL),
                (862, 850, 851, 'TOOL', '订单原始数据', NULL, NULL, 'call-1', 'mcp_1__order'),
                (863, 850, 851, 'ASSISTANT', '订单已发货', '最终推理', NULL, NULL, NULL),
                (864, 850, 852, 'USER', '查物流', NULL, NULL, NULL, NULL),
                (865, 850, 852, 'ASSISTANT', '未完成的回复', NULL, NULL, NULL, NULL),
                (866, 850, 853, 'USER', '继续', NULL, NULL, NULL, NULL),
                (867, 850, 853, 'ASSISTANT', '达到步数上限', NULL, NULL, NULL, NULL),
                (868, 850, 854, 'USER', '其他用户的问题', NULL, NULL, NULL, NULL),
                (869, 850, 854, 'ASSISTANT', '其他用户的回复', NULL, NULL, NULL, NULL)
                """, json.writeValueAsString(List.of(call)));

        var failedCall = new ToolCall("call-2", "mcp_1__ship", "{}");
        jdbc.update("""
                INSERT INTO chat_message(id, session_id, run_id, role, content, tool_calls_json, tool_call_id, tool_name)
                VALUES (870, 850, 852, 'ASSISTANT', '查询中', ?, NULL, NULL),
                       (871, 850, 852, 'TOOL', '物流已更新', NULL, 'call-2', 'mcp_1__ship')
                """, json.writeValueAsString(List.of(failedCall)));

        assertThat(sessionContextLoader.loadHistory(850L, 3, ChatType.PLAYGROUND, 85L)).containsExactly(
                LlmMessage.user("查订单"), LlmMessage.assistant(null, null, List.of(call)),
                LlmMessage.toolResult(call.id(), call.name(), "订单原始数据", false),
                LlmMessage.assistant("订单已发货", null, List.of()),
                LlmMessage.user("查物流"), LlmMessage.assistant(null, null, List.of(failedCall)),
                LlmMessage.toolResult(failedCall.id(), failedCall.name(), "物流已更新", false),
                LlmMessage.user("继续"));
        assertThat(sessionContextLoader.loadHistory(850L, 1, ChatType.PLAYGROUND, 85L))
                .containsExactly(LlmMessage.user("继续"));
        assertThat(sessionContextLoader.loadHistory(850L, 3, ChatType.PLAYGROUND, 86L)).isEmpty();

        var steps = runAdminService.getDetail(851L, 85L).messages();
        assertThat(steps).extracting(message -> message.content())
                .containsExactly("查订单", "正在查询", "订单原始数据", "订单已发货");
        assertThat(steps.get(1).toolCalls()).containsExactly(call);
        assertThat(steps.get(2).toolCallId()).isEqualTo(call.id());
        assertThat(steps.getLast().reasoningContent()).isEqualTo("最终推理");
    }

    @Test
    @Transactional
    void channelHistoryCountsUserTurnsEvenWhenToolsProduceManyRows() {
        var jdbc = new JdbcTemplate(transactions.getDataSource());
        jdbc.update("""
                INSERT INTO agent_run(id, session_id, agent_id, channel_id, status) VALUES
                (871, 4, 3, 6, 'COMPLETED'), (872, 4, 3, 6, 'COMPLETED')
                """);
        jdbc.update("""
                INSERT INTO chat_message(id, session_id, run_id, role, content, tool_calls_json) VALUES
                (880, 4, 871, 'USER', '上轮提问', NULL),
                (881, 4, 871, 'ASSISTANT', '上轮回答', NULL),
                (882, 4, 872, 'USER', '本轮提问', NULL),
                (883, 4, 872, 'ASSISTANT', '检索中', '[{"name":"knowledge_search"}]')
                """);
        jdbc.update("""
                INSERT INTO chat_message(id, session_id, run_id, role, content)
                SELECT 884 + seq.n, 4, 872, 'TOOL', '工具结果' FROM SYSTEM_RANGE(1, 501) AS seq(n)
                """);
        jdbc.update("""
                INSERT INTO chat_message(id, session_id, run_id, role, content)
                VALUES (1386, 4, 872, 'ASSISTANT', '本轮回答')
                """);
        assertThat(sessionContextLoader.loadHistory(4L, 1, ChatType.DM, null)).containsExactly(
                LlmMessage.user("本轮提问"), LlmMessage.assistant("本轮回答", null, List.of()));
        assertThat(sessionContextLoader.loadHistory(4L, 2, ChatType.DM, null))
                .extracting(LlmMessage::content).containsExactly("上轮提问", "上轮回答", "本轮提问", "本轮回答");
    }

    @Test
    @Transactional
    void playgroundHistoryPagesByWholeTurnsAndResetsMissingCursors() throws Exception {
        var jdbc = new JdbcTemplate(transactions.getDataSource());
        jdbc.update("""
                INSERT INTO chat_session(id, session_key, source_type, owner_user_id, agent_id)
                VALUES (800, 'PLAYGROUND:80:cursor', 'PLAYGROUND', 80, 80)
                """);
        jdbc.update("""
                INSERT INTO agent_run(id, session_id, agent_id, owner_user_id, status) VALUES
                (810, 800, 80, 80, 'COMPLETED'), (811, 800, 80, 80, 'COMPLETED'),
                (812, 800, 80, 80, 'COMPLETED'), (813, 800, 80, 81, 'COMPLETED')
                """);
        jdbc.update("""
                INSERT INTO chat_message(id, session_id, run_id, role, content) VALUES
                (820, 800, 810, 'USER', 'first'), (821, 800, 810, 'ASSISTANT', 'one'),
                (822, 800, 811, 'USER', 'second'), (823, 800, 811, 'ASSISTANT', 'call'),
                (824, 800, 811, 'TOOL', 'result'), (825, 800, 811, 'ASSISTANT', 'two'),
                (826, 800, 812, 'USER', 'third'), (827, 800, 812, 'ASSISTANT', 'three'),
                (828, 800, 813, 'USER', 'foreign')
                """);
        String path = "/api/playground/sessions/PLAYGROUND:80:cursor/messages";
        var owner = signedIn(80, "ADMIN");
        mvc.perform(get(path).session(owner).param("limit", "1"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.items[*].id", contains(826, 827)))
                .andExpect(jsonPath("$.data.hasMore").value(true)).andExpect(jsonPath("$.data.reset").value(false));
        mvc.perform(get(path).session(owner).param("beforeId", "824").param("limit", "1"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.items[*].id", contains(826, 827)))
                .andExpect(jsonPath("$.data.reset").value(true));
        mvc.perform(get(path).session(owner).param("beforeId", "826").param("limit", "1"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.items[*].id", contains(822, 823, 824, 825)))
                .andExpect(jsonPath("$.data.hasMore").value(true));
        mvc.perform(get(path).session(owner).param("beforeId", "822").param("limit", "1"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.items[*].id", contains(820, 821)))
                .andExpect(jsonPath("$.data.hasMore").value(false));
        mvc.perform(get(path).session(owner).param("afterId", "821").param("limit", "1"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.items[*].id", contains(822, 823, 824, 825)))
                .andExpect(jsonPath("$.data.hasMore").value(true));
        mvc.perform(get(path).session(owner).param("afterId", "823").param("limit", "1"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.items[*].id", contains(824, 825, 826, 827)))
                .andExpect(jsonPath("$.data.hasMore").value(false));
        mvc.perform(get(path).session(owner).param("afterId", "827"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.items").isEmpty());
        mvc.perform(get(path).session(owner).param("beforeId", "826").param("afterId", "823"))
                .andExpect(status().isBadRequest());
        mvc.perform(get(path).session(owner).param("limit", "51")).andExpect(status().isBadRequest());
        for (String cursor : List.of("beforeId", "afterId")) {
            mvc.perform(get(path).session(signedIn(81, "SUPER_ADMIN")).param(cursor, "823"))
                    .andExpect(status().isNotFound());
            mvc.perform(get(path).session(owner).param(cursor, "828").param("limit", "1"))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.data.reset").value(true))
                    .andExpect(jsonPath("$.data.items[*].id", contains(826, 827)));
        }
        mvc.perform(write(owner, delete(path))).andExpect(status().isOk());
        for (String cursor : List.of("beforeId", "afterId")) {
            mvc.perform(get(path).session(owner).param(cursor, "823"))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.data.reset").value(true))
                    .andExpect(jsonPath("$.data.hasMore").value(false)).andExpect(jsonPath("$.data.items").isEmpty());
        }
        assertThat(jdbc.queryForList("SELECT id FROM chat_message WHERE session_id=800", Long.class))
                .containsExactly(828L);
    }

    @Test
    @Transactional
    void queuedAndRunningPlaygroundRunsBlockClearingAndDeletionAcrossTabs() throws Exception {
        var jdbc = new JdbcTemplate(transactions.getDataSource());
        jdbc.update("""
                INSERT INTO chat_session(id, session_key, source_type, owner_user_id, agent_id)
                VALUES (830, 'PLAYGROUND:81:active', 'PLAYGROUND', 81, 81)
                """);
        jdbc.update("""
                INSERT INTO agent_run(id, session_id, agent_id, owner_user_id, status)
                VALUES (831, 830, 81, 81, 'QUEUED')
                """);
        jdbc.update("""
                INSERT INTO chat_message(id, session_id, run_id, role, content)
                VALUES (832, 830, 831, 'USER', 'keep')
                """);
        String path = "/api/playground/sessions/PLAYGROUND:81:active";
        var owner = signedIn(81, "ADMIN");
        for (String state : List.of("QUEUED", "RUNNING")) {
            jdbc.update("UPDATE agent_run SET status=? WHERE id=831", state);
            mvc.perform(write(owner, delete(path + "/messages"))).andExpect(status().isConflict());
            mvc.perform(write(owner, delete(path))).andExpect(status().isConflict());
            mvc.perform(get(path + "/messages").session(owner)).andExpect(status().isOk())
                    .andExpect(jsonPath("$.data.items[*].content", contains("keep")));
        }
        jdbc.update("UPDATE agent_run SET status='FAILED' WHERE id=831");
        mvc.perform(write(owner, delete(path + "/messages"))).andExpect(status().isOk());
        mvc.perform(write(owner, delete(path))).andExpect(status().isOk());
        mvc.perform(get("/api/admin/runs/831").session(owner)).andExpect(status().isOk())
                .andExpect(jsonPath("$.data.messages").isEmpty());
    }

    @Test
    void runCursorAndCountRespectTheSameVisibilityAndFilters() throws Exception {
        String path = "/api/admin/runs";
        for (long id : List.of(7L, 8L)) {
            var owner = signedIn(id, id == 7 ? "ADMIN" : "SUPER_ADMIN");
            int first = id == 7 ? 18 : 11;
            int total = id == 7 ? 2 : 1;
            mvc.perform(get(path).session(owner).param("agentId", "3").param("sourceType", "playground")
                            .param("countOnly", "true"))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.data").value(total));
            mvc.perform(get(path).session(owner).param("agentId", "3").param("sourceType", "playground")
                            .param("pageSize", "1").param("includeTotal", "false"))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.data.total").value(nullValue()))
                    .andExpect(jsonPath("$.data.hasMore").value(total > 1))
                    .andExpect(jsonPath("$.data.items[*].id", contains(first)));
            var next = mvc.perform(get(path).session(owner).param("agentId", "3").param("sourceType", "playground")
                            .param("page", "2").param("pageSize", "1").param("beforeId", String.valueOf(first)))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.data.total").value(total))
                    .andExpect(jsonPath("$.data.hasMore").value(false));
            if (id == 7) next.andExpect(jsonPath("$.data.items[*].id", contains(10)));
            else next.andExpect(jsonPath("$.data.items").isEmpty());
            mvc.perform(get(path).session(owner).param("channelId", "6").param("countOnly", "true"))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.data").value(1));
            mvc.perform(get(path).session(owner).param("channelId", "6").param("includeTotal", "false"))
                    .andExpect(status().isOk()).andExpect(jsonPath("$.data.items[*].id", contains(13)));
        }
        mvc.perform(get(path).session(signedIn(7, "ADMIN")).param("beforeId", "0"))
                .andExpect(status().isBadRequest());
    }

    @Test
    void aQueuedRunAndItsNewSessionBelongToTheSignedInUser() throws Exception {
        var agent = new AgentRuntimeSpec(6L, "A", "NATIVE", 5L, "sys", null, null, 10, 180, 8000, 20,
                true, List.of(), "AUTO", 5, 0.3, 6000, List.of(), false, List.of());
        when(agents.findRuntimeSpec(6L)).thenReturn(java.util.Optional.of(agent));
        when(models.checkChatModelReady(5L, false)).thenReturn(null);
        var task = ArgumentCaptor.forClass(Runnable.class);
        when(queue.submit(startsWith("PLAYGROUND:6:"), task.capture())).thenReturn(true);
        var owner = signedIn(20, "ADMIN");
        var stream = mvc.perform(write(owner, post("/api/playground/chat/stream"))
                        .content("{\"agentId\":6,\"ownerUserId\":8,\"senderName\":\"spoof\",\"message\":\"sample\"}"))
                .andExpect(request().asyncStarted()).andReturn();
        var visible = runAdminService.list(20, 6L, null, "QUEUED", "PLAYGROUND", 1, 10).items();
        assertThat(visible).hasSize(1);
        var run = visible.getFirst();
        assertThat(run.sessionKey()).startsWith("PLAYGROUND:6:");
        String cancel = "/api/playground/runs/" + run.id() + "/cancel";
        mvc.perform(write(signedIn(8, "SUPER_ADMIN"), post(cancel))).andExpect(status().isNotFound());
        mvc.perform(write(owner, post(cancel))).andExpect(jsonPath("$.data.cancelled").value(true));
        task.getValue().run();
        mvc.perform(asyncDispatch(stream)).andExpect(status().isOk()).andExpect(content().string(containsString("CANCELLED")));
        mvc.perform(write(owner, post(cancel))).andExpect(jsonPath("$.data.cancelled").value(false));
    }

    @Test
    void sessionCreationIgnoresClientSuppliedIdentity() throws Exception {
        when(agents.exists(9L)).thenReturn(true);
        var admin = signedIn(9, "ADMIN");
        mvc.perform(write(admin, post("/api/playground/sessions")).content("{\"agentId\":9,\"ownerUserId\":8}"))
                .andExpect(status().isOk());
        mvc.perform(get("/api/playground/sessions?agentId=9").session(admin)).andExpect(jsonPath("$.data.length()").value(1));
        mvc.perform(get("/api/playground/sessions?agentId=9").session(signedIn(8, "SUPER_ADMIN")))
                .andExpect(jsonPath("$.data").isEmpty());
    }
}
