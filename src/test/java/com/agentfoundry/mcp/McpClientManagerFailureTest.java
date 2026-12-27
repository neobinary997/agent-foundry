package com.agentfoundry.mcp;

import com.agentfoundry.config.HttpProperties;
import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.gateway.ToolCall;
import io.modelcontextprotocol.client.McpSyncClient;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

class McpClientManagerFailureTest {
    @Test
    void transportFailureWarnsAboutUnknownOutcomeWithoutForwardingRawDiagnostics() {
        var manager = mock(McpClientManager.class);
        var router = new McpToolRouter(null, null, manager, null, new ObjectMapper());
        var config = new McpServerConfig(1L, "test", McpTransportType.STREAMABLE_HTTP,
                "http://localhost/mcp", Map.of(), "", 5);
        var registry = ToolRegistry.builder().registerServerTools(config,
                List.of(new McpToolDescriptor("write", "测试", Map.of())), null).build();
        when(manager.callTool(any(), any(), any(), any()))
                .thenThrow(new IllegalStateException("Connection closed: private-diagnostic-marker"));

        var result = router.execute(registry, new ToolCall("id", "mcp_1__write", "{}"),
                1024, CancellationToken.none());

        assertThat(result.isError()).isTrue();
        assertThat(result.content()).doesNotContain("private-diagnostic-marker").contains("执行结果未知");
    }

    @Test
    void connectionFailureDoesNotReplayToolCall() {
        var manager = spy(new McpClientManager(new HttpProperties(), new ObjectMapper()));
        var client = mock(McpSyncClient.class);
        var config = new McpServerConfig(1L, "test", McpTransportType.STREAMABLE_HTTP,
                "http://localhost/mcp", Map.of(), "", 5);
        doReturn(client).when(manager).getOrCreateClient(config);
        when(client.callTool(any())).thenThrow(new IllegalStateException("Connection closed"));

        assertThatThrownBy(() -> manager.callTool(config, "write", Map.of(), CancellationToken.none()))
                .isInstanceOf(IllegalStateException.class);
        verify(client, times(1)).callTool(any());
    }

    @Test
    void cancelledCallDoesNotConnect() {
        var manager = spy(new McpClientManager(new HttpProperties(), new ObjectMapper()));
        var config = new McpServerConfig(1L, "test", McpTransportType.STREAMABLE_HTTP,
                "http://localhost/mcp", Map.of(), "", 5);
        var token = new CancellationToken();
        token.cancel();
        assertThat(manager.callTool(config, "write", Map.of(), token).isError()).isTrue();
        verify(manager, never()).getOrCreateClient(any());
    }

    @Test
    void cancelledSyncDoesNotBuildClient() {
        var manager = spy(new McpClientManager(new HttpProperties(), new ObjectMapper()));
        var config = new McpServerConfig(1L, "test", McpTransportType.STREAMABLE_HTTP,
                "http://localhost/mcp", Map.of(), "", 5);
        var token = new CancellationToken();
        token.cancel();
        assertThatThrownBy(() -> manager.syncTools(config, token))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("已取消");
        verify(manager, never()).buildClient(any());
    }

    @Test
    void cancellingInFlightSyncClosesClientImmediately() {
        var manager = spy(new McpClientManager(new HttpProperties(), new ObjectMapper()));
        var client = mock(McpSyncClient.class);
        var config = new McpServerConfig(1L, "test", McpTransportType.STREAMABLE_HTTP,
                "http://localhost/mcp", Map.of(), "", 5);
        var token = new CancellationToken();
        doReturn(client).when(manager).buildClient(config);
        when(client.initialize()).thenAnswer(inv -> {
            token.cancel();
            throw new RuntimeException("interrupted");
        });

        assertThatThrownBy(() -> manager.syncTools(config, token))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("已取消");
        verify(client, atLeastOnce()).close();
        assertThat(Thread.currentThread().isInterrupted()).isFalse();
    }
}
