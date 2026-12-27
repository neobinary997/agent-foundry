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
        var router = new McpToolRouter(null, manager, null, new ObjectMapper());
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

        var token = new CancellationToken();
        assertThatThrownBy(() -> manager.callTool(config, "write", Map.of(), token))
                .isInstanceOf(IllegalStateException.class);
        assertThat(token.listenerCount()).isZero();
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

    @Test
    void routerValidatesJsonAndSchemaBeforeCallingRemoteServer() {
        var manager = mock(McpClientManager.class);
        var router = new McpToolRouter(null, manager, null, new ObjectMapper());
        var config = new McpServerConfig(1L, "erp", McpTransportType.STREAMABLE_HTTP,
                "http://localhost/mcp", Map.of(), "", 5);
        Map<String, Object> schema = Map.of(
                "type", "object",
                "required", List.of("orderId"),
                "additionalProperties", false,
                "properties", Map.of(
                        "orderId", Map.of("type", "string"),
                        "limit", Map.of("type", "integer")
                )
        );
        var registry = ToolRegistry.builder().registerServerTools(config,
                List.of(new McpToolDescriptor("get_order", "查询订单", schema)), null).build();

        var badJson = router.execute(registry, new ToolCall("1", "mcp_1__get_order", "{bad"), 1024, CancellationToken.none());
        assertThat(badJson.isError()).isTrue();
        assertThat(badJson.content()).contains("JSON 格式无效");

        var nonObject = router.execute(registry, new ToolCall("2", "mcp_1__get_order", "[1,2]"), 1024, CancellationToken.none());
        assertThat(nonObject.isError()).isTrue();
        assertThat(nonObject.content()).contains("JSON 对象");

        var missingReq = router.execute(registry, new ToolCall("3", "mcp_1__get_order", "{}"), 1024, CancellationToken.none());
        assertThat(missingReq.isError()).isTrue();
        assertThat(missingReq.content()).contains("缺少必填字段").contains("orderId");

        var extraField = router.execute(registry, new ToolCall("4", "mcp_1__get_order", "{\"orderId\":\"A1\",\"foo\":1}"),
                1024, CancellationToken.none());
        assertThat(extraField.isError()).isTrue();
        assertThat(extraField.content()).contains("未定义字段").contains("foo");

        var wrongType = router.execute(registry, new ToolCall("5", "mcp_1__get_order", "{\"orderId\":\"A1\",\"limit\":\"ten\"}"),
                1024, CancellationToken.none());
        assertThat(wrongType.isError()).isTrue();
        assertThat(wrongType.content()).contains("类型不匹配").contains("limit");

        verifyNoInteractions(manager);

        when(manager.callTool(any(), eq("get_order"), eq(Map.of("orderId", "A1", "limit", 10)), any()))
                .thenReturn(new McpClientManager.RawCallResult(false, "{\"ok\":true}"));
        var valid = router.execute(registry, new ToolCall("6", "mcp_1__get_order", "{\"orderId\":\"A1\",\"limit\":10}"),
                1024, CancellationToken.none());
        assertThat(valid.isError()).isFalse();
        assertThat(valid.content()).isEqualTo("{\"ok\":true}");
    }
}
