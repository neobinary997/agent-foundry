package com.agentfoundry.agent;

import org.apache.ibatis.builder.xml.XMLMapperBuilder;
import org.apache.ibatis.io.Resources;
import org.apache.ibatis.session.Configuration;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;

class AgentSummaryMapperTest {
    @Test
    void projectsOnlySummaryFieldsAndUsesSameBoundFiltersForCountAndPage() throws Exception {
        var configuration = new Configuration();
        for (String name : List.of("Agent", "AgentMcpBinding", "McpServer", "LlmModel", "LlmProvider")) {
            String resource = "mapper/" + name + "Mapper.xml";
            try (var input = Resources.getResourceAsStream(resource)) {
                new XMLMapperBuilder(input, configuration, resource, configuration.getSqlFragments()).parse();
            }
        }
        var params = Map.of("keyword", "demo%", "modelIds", List.of(2L, 5L), "enabled", true,
                "limit", 20, "offset", 40L);
        String prefix = AgentMapper.class.getName() + ".";
        for (String id : List.of("findSummaries", "findPage", "countFiltered")) {
            var sql = configuration.getMappedStatement(prefix + id).getBoundSql(params).getSql()
                    .replaceAll("\\s+", " ");
            assertThat(sql).contains("a.enabled = ?", "strpos(lower(a.name), ?)", "a.model_id IN (?,?)")
                    .doesNotContain("demo%");
        }
        assertThat(configuration.getMappedStatement(prefix + "findSummaries").getBoundSql(params).getSql())
                .contains("knowledge_count", "mcp_count").doesNotContain("system_prompt", "runtime_config_json");
        String mcp = "com.agentfoundry.mcp.McpServerMapper.findSummaries";
        assertThat(configuration.getMappedStatement(mcp).getBoundSql(Map.of()).getSql())
                .contains("tools_count").doesNotContain("cached_tools_json", "auth_headers_encrypted");
        String providers = "com.agentfoundry.llm.LlmProviderMapper.findSummaries";
        assertThat(configuration.getMappedStatement(providers).getBoundSql(Map.of()).getSql())
                .doesNotContain("api_key_encrypted", "extra_headers_enc");
        var bindings = configuration.getMappedStatement(AgentMcpBindingMapper.class.getName() + ".insertBatch")
                .getBoundSql(Map.of("rows", List.of(new AgentMcpBindingEntity(), new AgentMcpBindingEntity())));
        assertThat(bindings.getParameterMappings()).hasSize(6);
    }
}
