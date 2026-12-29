package com.agentfoundry.assembly;

import com.agentfoundry.mcp.McpServerConfig;
import com.agentfoundry.mcp.McpToolDescriptor;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.McpTransportType;
import com.agentfoundry.mcp.ToolExecutionResult;
import com.agentfoundry.mcp.ToolRegistry;
import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.ToolCall;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.*;

class ToolAssemblerTest {
    @Test
    void sameRemoteNameKeepsItsNamespaceAndAmbiguousOrDeniedToolsNeverRun() {
        var router = mock(McpToolRouter.class);
        var search = mock(KnowledgeSearchTool.class);
        var server = new McpServerConfig(1L, "crm", McpTransportType.STREAMABLE_HTTP,
                "http://localhost:9001/mcp", Map.of(), "", 30);
        var descriptors = List.of("knowledge_search", "denied", "a.b", "a-b", "a_b", "a/b").stream()
                .map(name -> new McpToolDescriptor(name, name, Map.of())).toList();
        var registry = ToolRegistry.builder().registerServerTools(server, descriptors,
                Set.of("knowledge_search", "a.b", "a-b", "a_b", "a/b")).build();
        var tools = new ToolAssembler(router).assemble(registry, search, ignored -> {});
        assertThat(tools).extracting(t -> t.definition().name())
                .containsExactlyInAnyOrder("knowledge_search", "mcp_1__knowledge_search", "mcp_1__a-b");
        var token = CancellationToken.none();
        var remoteCall = new ToolCall("id", "mcp_1__knowledge_search", "{}");
        var remoteResult = new ToolExecutionResult(false, "remote", 1, "crm");
        when(router.execute(registry, remoteCall, 1000, token)).thenReturn(remoteResult);
        var remote = tools.stream().filter(t -> t.definition().name().equals(remoteCall.name())).findFirst().orElseThrow();
        assertThat(remote.execute(remoteCall, 1000, token).content()).isEqualTo("remote");
        var auto = new ToolAssembler(router).assemble(registry, null, ignored -> {});
        assertThat(auto).extracting(t -> t.definition().name()).doesNotContain("knowledge_search");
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
