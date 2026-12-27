package com.agentfoundry;

import com.agentfoundry.agent.AgentAdminController;
import com.agentfoundry.mcp.McpServerAdminController;
import com.agentfoundry.llm.ModelAdminController;
import com.agentfoundry.llm.ProviderAdminController;
import com.agentfoundry.agent.AgentAdminService;
import com.agentfoundry.mcp.McpServerAdminService;
import com.agentfoundry.llm.ModelAdminService;
import com.agentfoundry.operation.OperationRegistry;
import com.agentfoundry.llm.ProviderAdminService;
import org.junit.jupiter.api.Test;
import org.springframework.core.ParameterNameDiscoverer;
import org.springframework.web.servlet.mvc.method.annotation.RequestMappingHandlerAdapter;

import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;
import static org.springframework.test.web.servlet.setup.MockMvcBuilders.standaloneSetup;

class ControllerParameterBindingTest {

    @Test
    void bindsQueryAndPathParametersWithoutCompilerMetadata() throws Exception {
        var providers = mock(ProviderAdminService.class);
        var operations = new OperationRegistry();
        var mvc = standaloneSetup(new ProviderAdminController(providers, operations),
                new ModelAdminController(mock(ModelAdminService.class)),
                new McpServerAdminController(mock(McpServerAdminService.class), operations),
                new AgentAdminController(mock(AgentAdminService.class))).build();
        // 模拟 IDE 编译时未开启 -parameters，即使 Maven 保留了参数名也能复现。
        mvc.getDispatcherServlet().getWebApplicationContext().getBean(RequestMappingHandlerAdapter.class)
                .setParameterNameDiscoverer(mock(ParameterNameDiscoverer.class));

        for (String resource : new String[]{"providers", "models", "mcp-servers", "agents"}) {
            mvc.perform(get("/api/admin/" + resource)).andExpect(status().isOk());
        }
        mvc.perform(get("/api/admin/providers").param("keyword", "demo").param("enabled", "true"))
                .andExpect(status().isOk());
        verify(providers).list("demo", null, true);

        mvc.perform(get("/api/admin/providers/42")).andExpect(status().isOk());
        verify(providers).getById(42L);
    }
}
