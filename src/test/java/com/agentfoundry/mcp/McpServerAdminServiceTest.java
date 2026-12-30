package com.agentfoundry.mcp;

import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.exception.BizException;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import tools.jackson.databind.ObjectMapper;

import java.security.SecureRandom;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static com.agentfoundry.mcp.McpToolRouter.Unavailable.*;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class McpServerAdminServiceTest {

    @Mock
    private McpServerMapper mcpServerMapper;
    @Mock
    private McpServerBindings agentBindings;

    private CryptoService cryptoService;

    @BeforeEach
    void setUp() {
        byte[] key = new byte[32];
        new SecureRandom().nextBytes(key);
        cryptoService = new CryptoService(Base64.getEncoder().encodeToString(key));
    }

    @Test
    void summaryReadsOnlyCountsAndStatusWithoutParsingToolsOrHeaders() {
        var router = mock(McpToolRouter.class);
        var service = new McpServerAdminService(mcpServerMapper, agentBindings,
                mock(McpClientManager.class), router, cryptoService, new ObjectMapper());
        var summary = new McpServerAdminService.Summary(1L, "maps", true, "OK", 24);
        when(mcpServerMapper.findSummaries("maps", "SSE", true)).thenReturn(List.of(summary));
        assertThat(service.summaries(" maps ", "sse", true)).containsExactly(summary);
        var item = new McpServerAdminService.ListItem(1L, "maps", "地图", "SSE", "https://example.test/sse",
                true, "OK", 24, true);
        when(mcpServerMapper.findCompact("maps", "SSE", true)).thenReturn(List.of(item));
        assertThat(service.compactList(" maps ", "sse", true)).containsExactly(item);
        org.mockito.Mockito.verifyNoInteractions(router);
    }

    @Test
    void createAndUpdatePersistTrimmedMcpQueryValues() {
        var service = new McpServerAdminService(mcpServerMapper, agentBindings,
                mock(McpClientManager.class), mock(McpToolRouter.class), cryptoService, new ObjectMapper());
        var saved = new McpServerEntity();
        saved.setId(1L);
        when(mcpServerMapper.insert(any())).thenAnswer(call -> {
            McpServerEntity row = call.getArgument(0);
            row.setId(1L);
            saved.setEndpointUrl(row.getEndpointUrl());
            saved.setTimeoutSeconds(row.getTimeoutSeconds());
            return 1;
        });
        when(mcpServerMapper.findById(1L)).thenReturn(saved);

        var created = service.create(new SaveMcpServerRequest("maps", null, "STREAMABLE_HTTP",
                "https://mcp.amap.com/mcp?key= TEST_ONLY", null, false, null, 30, true));
        assertThat(created.endpointUrl()).isEqualTo("https://mcp.amap.com/mcp?key=TEST_ONLY");

        service.update(1L, new SaveMcpServerRequest("maps", null, "SSE",
                "https://example.com/sse?env=dev &key=  UPDATED", null, false, null, 30, true));
        verify(mcpServerMapper).update(saved);
        assertThat(saved.getEndpointUrl()).isEqualTo("https://example.com/sse?env=dev&key=UPDATED");
    }

    @Test
    void mcpHeaderEditsPreserveUntouchedValuesAndReturnOnlyKeys() {
        var mapper = new ObjectMapper();
        var service = new McpServerAdminService(mcpServerMapper, agentBindings,
                mock(McpClientManager.class), mock(McpToolRouter.class), cryptoService, mapper);
        var saved = new McpServerEntity();
        saved.setId(1L);
        var original = cryptoService.encrypt("""
                {"Authorization":"saved-value","X-Old":"before","X-Remove":"remove-me"}
                """);
        saved.setAuthHeadersEncrypted(original);
        when(mcpServerMapper.findById(1L)).thenReturn(saved);
        var unchanged = service.update(1L, headerRequest(null, false, null));
        assertThat(saved.getAuthHeadersEncrypted()).isEqualTo(original);
        assertThat(unchanged.authHeaderKeys()).containsExactly("Authorization", "X-Old", "X-Remove");

        var changes = mapper.readValue("""
                {"name":"maps","transportType":"SSE","endpointUrl":"https://example.com/sse",
                 "headerChanges":{"x-old":"updated-value","X-Remove":null,"X-New":"new-value"}}
                """, SaveMcpServerRequest.class);
        var view = service.update(1L, changes);
        assertThat(view.authHeaderKeys()).containsExactlyInAnyOrder("Authorization", "x-old", "X-New");
        assertThat(mapper.writeValueAsString(view)).doesNotContain("saved-value", "updated-value", "new-value");
        assertThat(mapper.readTree(cryptoService.decrypt(saved.getAuthHeadersEncrypted())))
                .isEqualTo(mapper.valueToTree(Map.of("Authorization", "saved-value", "x-old", "updated-value", "X-New", "new-value")));

        service.update(1L, headerRequest(Map.of("X-Only", "replacement"), false, null));
        assertThat(service.getById(1L).authHeaderKeys()).containsExactly("X-Only");
        service.update(1L, headerRequest(null, false, java.util.Collections.singletonMap("X-Only", null)));
        assertThat(saved.getAuthHeadersEncrypted()).isNull();
        service.update(1L, headerRequest(null, false, Map.of("X-New", "added")));
        assertThat(service.getById(1L).authHeaderKeys()).containsExactly("X-New");
        assertThat(service.update(1L, headerRequest(null, true, null)).hasAuthHeaders()).isFalse();
    }

    @Test
    void unreadableMcpHeadersCannotBeSilentlyOverwrittenByPartialEdits() {
        var service = new McpServerAdminService(mcpServerMapper, agentBindings,
                mock(McpClientManager.class), mock(McpToolRouter.class), cryptoService, new ObjectMapper());
        var saved = new McpServerEntity();
        saved.setAuthHeadersEncrypted("invalid-ciphertext");
        when(mcpServerMapper.findById(1L)).thenReturn(saved);
        assertThat(service.getById(1L).hasAuthHeaders()).isTrue();
        assertThat(service.getById(1L).authHeaderKeys()).isEmpty();
        assertThatThrownBy(() -> service.update(1L, headerRequest(null, false, Map.of("X-New", "sample"))))
                .isInstanceOf(BizException.class);
        assertThat(saved.getAuthHeadersEncrypted()).isEqualTo("invalid-ciphertext");
    }

    @Test
    void deletingBoundServerDetachesAgentsAndClosesClient() {
        var clients = mock(McpClientManager.class);
        var service = new McpServerAdminService(mcpServerMapper, agentBindings,
                clients, mock(McpToolRouter.class), cryptoService, new ObjectMapper());
        when(mcpServerMapper.findById(2L)).thenReturn(new McpServerEntity());
        when(agentBindings.count(2L)).thenReturn(3L);
        assertThat(service.bindingCount(2L)).isEqualTo(3);
        when(mcpServerMapper.deleteById(2L)).thenReturn(1);
        service.delete(2L);
        verify(agentBindings).detachAll(2L);
        verify(clients).invalidate(2L);
        when(mcpServerMapper.deleteById(2L)).thenReturn(0);
        assertThatThrownBy(() -> service.delete(2L)).isInstanceOf(BizException.class);
        verify(agentBindings).detachAll(2L);
    }

    @Test
    void routerHonorsNullAllowAllAndEmptyDenyAll() {
        McpServerEntity server = new McpServerEntity();
        server.setId(2L);
        server.setName("example");
        server.setTransportType("STREAMABLE_HTTP");
        server.setEnabled(true);
        server.setCachedToolsJson("[{\"name\":\"lookup\"}]");
        when(mcpServerMapper.findByIds(List.of(2L))).thenReturn(List.of(server));
        McpToolRouter router = new McpToolRouter(mcpServerMapper, null, cryptoService, new ObjectMapper());

        assertThat(router.resolveTools(List.of(new McpBindingSpec(2L, null)), Set.of(), true).registry().size()).isOne();
        assertThat(router.resolveTools(List.of(new McpBindingSpec(2L, Set.of())), Set.of(), true).registry().isEmpty()).isTrue();
    }

    @Test
    void historicalToolsAreCheckedAgainstTheCurrentRegistryWithoutRebindingOldServers() {
        var active = new McpServerEntity();
        active.setId(2L);
        active.setTransportType("SSE");
        active.setEnabled(true);
        active.setCachedToolsJson("""
                [{"name":"read"},{"name":"write"},{"name":"a.b"},{"name":"a-b"},{"name":"a_b"}]
                """);
        var disabled = new McpServerEntity();
        disabled.setId(3L);
        disabled.setEnabled(false);
        when(mcpServerMapper.findByIds(List.of(2L, 3L))).thenReturn(List.of(active, disabled));
        when(mcpServerMapper.findSummariesByIds(any())).thenReturn(
                List.of(new McpServerSummary(4L, "old", "SSE", "OK", true)));
        var router = new McpToolRouter(mcpServerMapper, null, cryptoService, new ObjectMapper());
        var bindings = List.of(new McpBindingSpec(2L, Set.of("read", "a.b", "a_b")), new McpBindingSpec(3L, null));
        var resolved = router.resolveTools(bindings, Set.of("mcp_2__read", "mcp_2__write", "mcp_2__a_b",
                "mcp_2__old", "mcp_3__read", "mcp_4__read", "mcp_5__read", "knowledge_search",
                "mcp_9999999999999999999__bad", "mcp_4__bad\ntext"), true);
        assertThat(resolved.registry().toolDefinitions()).extracting(d -> d.name()).containsExactly("mcp_2__read");
        assertThat(resolved.unavailable()).containsExactlyInAnyOrderEntriesOf(Map.of(
                "mcp_2__write", NOT_ALLOWED, "mcp_2__old", NOT_LISTED, "mcp_2__a_b", NAME_CONFLICT,
                "mcp_3__read", DISABLED, "mcp_4__read", UNBOUND, "mcp_5__read", SERVER_MISSING));
        verify(mcpServerMapper).findSummariesByIds(org.mockito.ArgumentMatchers.argThat(
                ids -> ids.size() == 2 && ids.containsAll(List.of(4L, 5L))));
    }

    @Test
    void unsupportedModelDoesNotResolveCredentialsForHistoricalTools() {
        var router = new McpToolRouter(mcpServerMapper, null, cryptoService, new ObjectMapper());
        var result = router.resolveTools(List.of(new McpBindingSpec(2L, null)), Set.of("mcp_2__read"), false);
        assertThat(result.registry().isEmpty()).isTrue();
        assertThat(result.unavailable()).containsOnlyKeys("mcp_2__read").containsValue(MODEL_UNSUPPORTED);
        org.mockito.Mockito.verifyNoInteractions(mcpServerMapper);
    }

    private SaveMcpServerRequest headerRequest(Map<String, String> headers, boolean clear, Map<String, String> changes) {
        return new SaveMcpServerRequest("maps", null, "SSE", "https://example.com/sse",
                headers, clear, changes, 30, true);
    }
}
