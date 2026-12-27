package com.agentfoundry.admin.service;

import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.mcp.McpClientManager;
import com.agentfoundry.mcp.McpServerConfig;
import com.agentfoundry.mcp.McpToolRouter;
import com.agentfoundry.mcp.McpTransportType;
import com.agentfoundry.persistence.entity.McpServerEntity;
import com.agentfoundry.persistence.mapper.AgentMcpBindingMapper;
import com.agentfoundry.persistence.mapper.McpServerMapper;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

class McpSyncCancellationTest {

    @Test
    void cancelledSyncDoesNotOverwriteDatabaseStatusWithFailed() {
        var mapper = mock(McpServerMapper.class);
        var bindingMapper = mock(AgentMcpBindingMapper.class);
        var clientManager = mock(McpClientManager.class);
        var router = mock(McpToolRouter.class);
        var crypto = mock(CryptoService.class);
        var service = new McpServerAdminService(mapper, bindingMapper, clientManager, router, crypto, new ObjectMapper());

        var entity = new McpServerEntity();
        entity.setId(5L);
        entity.setName("demo-mcp");
        entity.setSyncStatus("OK");
        entity.setCachedToolsJson("[]");
        var config = new McpServerConfig(5L, "demo-mcp", McpTransportType.STREAMABLE_HTTP,
                "http://localhost/mcp", Map.of(), "", 15);
        when(mapper.findById(5L)).thenReturn(entity);
        when(router.toConfig(entity)).thenReturn(config);

        var token = new CancellationToken();
        when(clientManager.syncTools(config, token)).thenAnswer(inv -> {
            token.cancel();
            throw new IllegalStateException("MCP 工具同步已取消");
        });

        var result = service.syncTools(5L, token);

        assertThat(result.success()).isFalse();
        assertThat(result.errorMessage()).isEqualTo("同步已取消");
        verify(mapper, never()).updateSyncResult(any(), any(), any(), any(), any());
    }
}
