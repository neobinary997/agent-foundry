package com.agentfoundry.runtime;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.gateway.ToolCall;
import com.agentfoundry.gateway.ToolDefinition;
import com.agentfoundry.mcp.McpServerConfig;
import com.agentfoundry.mcp.McpToolDescriptor;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.McpTransportType;
import com.agentfoundry.mcp.ToolExecutionResult;
import com.agentfoundry.mcp.ToolRegistry;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.*;

class RunToolsTest {
    @Test
    void sameRemoteNameKeepsItsNamespaceAndAmbiguousOrDeniedToolsNeverRun() {
        var router = mock(McpToolRouter.class);
        var search = mock(KnowledgeSearchTool.class);
        when(search.available()).thenReturn(true);
        var server = new McpServerConfig(1L, "crm", McpTransportType.STREAMABLE_HTTP,
                "http://localhost:9001/mcp", Map.of(), "", 30);
        var descriptors = List.of("knowledge_search", "denied", "a.b", "a-b", "a_b", "a/b").stream()
                .map(name -> new McpToolDescriptor(name, name, Map.of())).toList();
        var registry = ToolRegistry.builder().registerServerTools(server, descriptors,
                Set.of("knowledge_search", "a.b", "a-b", "a_b", "a/b")).build();
        var tools = new RunTools(registry, router, search, ignored -> {});
        assertThat(tools.definitions()).extracting(ToolDefinition::name)
                .containsExactlyInAnyOrder("knowledge_search", "mcp_1__knowledge_search", "mcp_1__a-b");
        var token = CancellationToken.none();
        var remoteCall = new ToolCall("id", "mcp_1__knowledge_search", "{}");
        var remoteResult = new ToolExecutionResult(false, "remote", 1, "crm");
        when(router.execute(registry, remoteCall, 1000, token)).thenReturn(remoteResult);
        assertThat(tools.execute(remoteCall, 1000, token).result()).isSameAs(remoteResult);
        for (String name : List.of("mcp_1__a_b", "mcp_1__denied", "unknown")) {
            assertThat(tools.execute(new ToolCall("id", name, "{}"), 1000, token).result().isError()).isTrue();
        }
        var auto = new RunTools(registry, router, null, ignored -> {});
        assertThat(auto.execute(new ToolCall("id", "knowledge_search", "{}"), 1000, token).result().isError()).isTrue();
        verify(router).execute(registry, remoteCall, 1000, token);
        verifyNoMoreInteractions(router);
        verify(search, never()).execute(any(), anyInt(), any());
    }

    @Test
    void legacyRunKeepsItsSourceOrderAndSingleAutomaticCall() {
        var old = """
                {"status":"HIT","durationMs":12,"hits":[{"knowledgeBaseId":1,"documentId":2,"chunkId":3,"score":0.85}]}
                """;
        var trace = new ObjectMapper().readValue(old, KnowledgeTrace.class);
        assertThat(trace.mode()).isEqualTo("AUTO");
        assertThat(trace.calls()).containsExactly(new KnowledgeTrace.Call("HIT", 12L, trace.hits()));
        assertThat(trace.hits().getFirst().chunkId()).isEqualTo(3L);
    }
}
