package com.agentfoundry.mcp;

import com.agentfoundry.config.HttpProperties;
import com.agentfoundry.common.concurrent.CancellationToken;
import okhttp3.mockwebserver.Dispatcher;
import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import okhttp3.mockwebserver.RecordedRequest;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CopyOnWriteArrayList;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class McpSupportTest {

    private final ObjectMapper objectMapper = new ObjectMapper();

    @Test
    void endpointUriParserSplitsBaseAndPathWithQuery() {
        McpEndpointUriParser.ParsedEndpoint parsed = McpEndpointUriParser.parse(
                "https://mcp.internal.example.com:8443/api/v1/mcp?tenant=dev&env=test"
        );
        assertThat(parsed.baseUri()).isEqualTo("https://mcp.internal.example.com:8443");
        assertThat(parsed.endpointPath()).isEqualTo("/api/v1/mcp?tenant=dev&env=test");

        McpEndpointUriParser.ParsedEndpoint rootOnly = McpEndpointUriParser.parse("http://localhost:8000");
        assertThat(rootOnly.baseUri()).isEqualTo("http://localhost:8000");
        assertThat(rootOnly.endpointPath()).isEqualTo("/");

        assertThatThrownBy(() -> McpEndpointUriParser.parse("ftp://invalid.example.com"))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void endpointTrimsPastedQueryParametersWithoutRewritingValues() {
        var parsed = McpEndpointUriParser.parse(
                " https://mcp.example.com/mcp?key= TEST_ONLY  & tenant =　a%20b+c==&flag&tenant=dev "
        );
        assertThat(parsed.endpointPath()).isEqualTo("/mcp?key=TEST_ONLY&tenant=a%20b+c==&flag&tenant=dev");

        for (String invalid : List.of("https://bad host/mcp", "https://example.com/bad path",
                "https://example.com/mcp?key=two words", "https://example.com/mcp?key= %ZZ")) {
            assertThatThrownBy(() -> McpEndpointUriParser.parse(invalid))
                    .isInstanceOf(IllegalArgumentException.class)
                    .hasMessage("MCP Endpoint URL 格式非法");
        }
    }

    @Test
    void toolNamespaceCodecAvoidsCollisionsAndEnforces64CharLimit() {
        String crmOrder = ToolNamespaceCodec.encode(1L, "search_order");
        String erpOrder = ToolNamespaceCodec.encode(2L, "search_order");
        assertThat(crmOrder).isEqualTo("mcp_1__search_order");
        assertThat(erpOrder).isEqualTo("mcp_2__search_order");
        assertThat(crmOrder).isNotEqualTo(erpOrder);

        String longToolName = "very_long_enterprise_order_analytics_query_tool_with_many_segments_v2_final";
        String encoded = ToolNamespaceCodec.encode(123L, longToolName);
        assertThat(encoded.length()).isLessThanOrEqualTo(64);
        assertThat(encoded).matches("^[a-zA-Z0-9_-]{1,64}$");
        assertThat(ToolNamespaceCodec.encode(123L, longToolName)).isEqualTo(encoded);
    }

    @Test
    void onlySqlNullAllowsAllToolsAndInvalidPoliciesNeverGrantAccess() {
        assertThat(ToolAllowlist.parse(objectMapper, null)).isNull();
        assertThat(ToolAllowlist.parse(objectMapper, "[\"lookup\"]")).containsExactly("lookup");
        for (String invalid : List.of("[]", "", "null", "{", "[null]", "[1]", "[\"lookup\",false]")) {
            assertThat(ToolAllowlist.parse(objectMapper, invalid)).as(invalid).isEmpty();
        }
    }

    @Test
    void toolRegistryAppliesNamespaceRoutingAndAllowedToolsWhitelist() {
        McpServerConfig crm = new McpServerConfig(1L, "crm-mcp", McpTransportType.STREAMABLE_HTTP,
                "http://localhost:9001/mcp", Map.of(), "", 30);
        McpServerConfig erp = new McpServerConfig(2L, "erp-mcp", McpTransportType.STREAMABLE_HTTP,
                "http://localhost:9002/mcp", Map.of(), "", 30);

        List<McpToolDescriptor> sharedTools = List.of(
                new McpToolDescriptor("search_order", "查询订单", Map.of("type", "object")),
                new McpToolDescriptor("delete_order", "删除订单", Map.of("type", "object"))
        );

        ToolRegistry registry = ToolRegistry.builder()
                .registerServerTools(crm, sharedTools, Set.of("search_order"))
                .registerServerTools(erp, sharedTools, null)
                .build();

        assertThat(registry.size()).isEqualTo(3);
        assertThat(registry.resolve("mcp_1__search_order")).isPresent()
                .get()
                .extracting(ToolRegistry.RegisteredTool::displayName, ToolRegistry.RegisteredTool::originalToolName)
                .containsExactly("crm-mcp / search_order", "search_order");
        assertThat(registry.resolve("mcp_1__delete_order")).isEmpty();
        assertThat(registry.resolve("mcp_2__search_order")).isPresent();
        assertThat(registry.resolve("mcp_2__delete_order")).isPresent();
    }

    @Test
    void toolResultTruncatorRespectsLimitAndProtectsUtf16SurrogatePairs() {
        assertThat(ToolResultTruncator.truncate("short", 10)).isEqualTo("short");

        // 4 ASCII chars + 1 emoji (2 UTF-16 code units = 6 chars total); limit=5 lands inside surrogate pair
        String withEmoji = "abcd\uD83D\uDE80xyz";
        String truncated = ToolResultTruncator.truncate(withEmoji, 5);
        assertThat(truncated).startsWith("abcd\n\n...[工具返回内容过长已截断：原始长度 9 字符，仅展示前 4 字符]");
        assertThat(Character.isHighSurrogate(truncated.charAt(3))).isFalse();
    }

    @Test
    void toolResultTruncatorPreservesValidJsonArraysAndDominantListFields() {
        StringBuilder arr = new StringBuilder("[");
        for (int i = 1; i <= 30; i++) {
            if (i > 1) arr.append(',');
            arr.append("{\"id\":").append(i).append(",\"name\":\"order-item-").append(i).append("\"}");
        }
        arr.append(']');

        String truncatedArr = ToolResultTruncator.truncate(arr.toString(), 320);
        assertThat(truncatedArr.length()).isLessThanOrEqualTo(320);
        JsonNode arrNode = objectMapper.readTree(truncatedArr);
        assertThat(arrNode.path("_truncated").asBoolean()).isTrue();
        assertThat(arrNode.path("_totalItems").asInt()).isEqualTo(30);
        assertThat(arrNode.path("_shownItems").asInt()).isGreaterThan(0).isLessThan(30);
        assertThat(arrNode.path("items").size()).isEqualTo(arrNode.path("_shownItems").asInt());

        String wrapped = "{\"code\":0,\"total\":30,\"data\":" + arr + "}";
        String truncatedObj = ToolResultTruncator.truncate(wrapped, 360);
        assertThat(truncatedObj.length()).isLessThanOrEqualTo(360);
        JsonNode objNode = objectMapper.readTree(truncatedObj);
        assertThat(objNode.path("code").asInt()).isZero();
        assertThat(objNode.path("total").asInt()).isEqualTo(30);
        assertThat(objNode.path("_truncated").asBoolean()).isTrue();
        assertThat(objNode.path("_truncatedField").asString()).isEqualTo("data");
        assertThat(objNode.path("data").size()).isEqualTo(objNode.path("_shownItems").asInt());
    }

    @Test
    void toolResultTruncatorUsesHeadAndTailForLongPlainText() {
        String logText = "START_HEADER_" + "L".repeat(800) + "_FINAL_ERROR_LINE";
        String truncated = ToolResultTruncator.truncate(logText, 240);
        assertThat(truncated)
                .startsWith("START_HEADER_")
                .contains("保留首尾内容")
                .endsWith("_FINAL_ERROR_LINE");
    }

    @Test
    void mcpClientManagerSyncsPaginatedToolsAndCallsToolOverStreamableHttp() throws Exception {
        List<String> observedAuthHeaders = new CopyOnWriteArrayList<>();
        List<String> observedMethods = new CopyOnWriteArrayList<>();
        List<String> observedPaths = new CopyOnWriteArrayList<>();

        try (MockWebServer server = new MockWebServer()) {
            server.setDispatcher(new Dispatcher() {
                @Override
                public MockResponse dispatch(RecordedRequest request) {
                    if ("DELETE".equalsIgnoreCase(request.getMethod())) {
                        return new MockResponse().setResponseCode(200);
                    }
                    if ("GET".equalsIgnoreCase(request.getMethod())) {
                        return new MockResponse().setResponseCode(405);
                    }
                    observedPaths.add(request.getPath());
                    String auth = request.getHeader("Authorization");
                    if (auth != null) {
                        observedAuthHeaders.add(auth);
                    }
                    String body = request.getBody().readUtf8();
                    JsonNode rpc = objectMapper.readTree(body);
                    String method = rpc.path("method").asString("");
                    observedMethods.add(method);

                    if ("notifications/initialized".equals(method)) {
                        return new MockResponse().setResponseCode(202);
                    }

                    JsonNode idNode = rpc.get("id");
                    if (idNode == null) {
                        return new MockResponse().setResponseCode(202);
                    }
                    Object idVal = idNode.isNumber() ? idNode.longValue() : idNode.asString();

                    if ("initialize".equals(method)) {
                        String resp = objectMapper.writeValueAsString(Map.of(
                                "jsonrpc", "2.0",
                                "id", idVal,
                                "result", Map.of(
                                        "protocolVersion", "2025-03-26",
                                        "capabilities", Map.of("tools", Map.of()),
                                        "serverInfo", Map.of("name", "mock-mcp", "version", "1.0.0")
                                )
                        ));
                        return new MockResponse()
                                .setResponseCode(200)
                                .addHeader("Content-Type", "application/json")
                                .addHeader("Mcp-Session-Id", "sess-001")
                                .setBody(resp);
                    }

                    if ("tools/list".equals(method)) {
                        String cursor = rpc.path("params").path("cursor").asString("");
                        Map<String, Object> result = cursor.isEmpty()
                                ? Map.of(
                                        "tools", List.of(Map.of(
                                                "name", "query_order",
                                                "description", "查询订单详情",
                                                "inputSchema", Map.of("type", "object", "properties", Map.of("orderId", Map.of("type", "string"))),
                                                "annotations", Map.of("readOnlyHint", true)
                                        )),
                                        "nextCursor", "page-2"
                                )
                                : Map.of(
                                        "tools", List.of(Map.of(
                                                "name", "list_users",
                                                "description", "查询用户列表",
                                                "inputSchema", Map.of("type", "object", "properties", Map.of())
                                        ))
                                );
                        String resp = objectMapper.writeValueAsString(Map.of(
                                "jsonrpc", "2.0",
                                "id", idVal,
                                "result", result
                        ));
                        return new MockResponse()
                                .setResponseCode(200)
                                .addHeader("Content-Type", "application/json")
                                .setBody(resp);
                    }

                    if ("tools/call".equals(method)) {
                        String orderId = rpc.path("params").path("arguments").path("orderId").asString("");
                        String resp = objectMapper.writeValueAsString(Map.of(
                                "jsonrpc", "2.0",
                                "id", idVal,
                                "result", Map.of(
                                        "isError", false,
                                        "content", List.of(Map.of("type", "text", "text", "订单 " + orderId + " 状态：已发货"))
                                )
                        ));
                        return new MockResponse()
                                .setResponseCode(200)
                                .addHeader("Content-Type", "application/json")
                                .setBody(resp);
                    }

                    return new MockResponse().setResponseCode(404);
                }
            });

            server.start();
            String endpointUrl = server.url("/api/mcp?env=test") + "&key= TEST_ONLY";
            HttpProperties props = new HttpProperties();
            McpClientManager manager = new McpClientManager(props, objectMapper);
            try {
                McpServerConfig config = new McpServerConfig(
                        7L,
                        "mock-mcp",
                        McpTransportType.STREAMABLE_HTTP,
                        endpointUrl,
                        Map.of("Authorization", "Bearer secret-test-token"),
                        "fp-1",
                        15
                );

                List<McpToolDescriptor> tools = manager.syncTools(config);
                assertThat(tools).extracting(McpToolDescriptor::name)
                        .containsExactly("query_order", "list_users");
                assertThat(tools).extracting(McpToolDescriptor::isReadOnly)
                        .containsExactly(true, false);

                McpClientManager.RawCallResult callResult = manager.callTool(
                        config,
                        "query_order",
                        Map.of("orderId", "ORD-99"),
                        CancellationToken.none()
                );
                assertThat(callResult.isError()).isFalse();
                assertThat(callResult.content()).isEqualTo("订单 ORD-99 状态：已发货");
                assertThat(observedAuthHeaders).isNotEmpty()
                        .allMatch("Bearer secret-test-token"::equals);
                assertThat(observedMethods).contains("initialize", "tools/list", "tools/call");
                assertThat(observedPaths).containsOnly("/api/mcp?env=test&key=TEST_ONLY");
            } finally {
                manager.destroy();
            }
        }
    }

    @Test
    void toolRegistryCompactsModelSchemasWhileKeepingRawSchemaForValidation() {
        McpServerConfig server = new McpServerConfig(
                3L, "天游观", McpTransportType.STREAMABLE_HTTP, "http://127.0.0.1/mcp", Map.of(), "fp", 15
        );
        Map<String, Object> rawSchema = Map.of(
                "$schema", "https://json-schema.org/draft/2020-12/schema",
                "$id", "urn:example:tool",
                "type", "object",
                "properties", Map.of(
                        "visit", Map.of(
                                "type", "string",
                                "format", "uuid",
                                "pattern", "^([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-8][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}|00000000-0000-0000-0000-000000000000)$",
                                "description", "来访凭据"
                        ),
                        "operation", Map.of(
                                "type", "string",
                                "pattern", "^[A-Za-z0-9_-]{1,32}$",
                                "description", "动作编号"
                        )
                ),
                "required", List.of("visit", "operation"),
                "additionalProperties", false
        );
        ToolRegistry registry = ToolRegistry.builder()
                .registerServerTools(server, List.of(new McpToolDescriptor("offer_incense", "上香", rawSchema)), null)
                .build();

        var def = registry.toolDefinitions().getFirst();
        Map<String, Object> modelParams = def.parametersSchema();
        assertThat(modelParams).doesNotContainKeys("$schema", "$id");
        @SuppressWarnings("unchecked")
        Map<String, Object> modelProps = (Map<String, Object>) modelParams.get("properties");
        @SuppressWarnings("unchecked")
        Map<String, Object> visitProp = (Map<String, Object>) modelProps.get("visit");
        @SuppressWarnings("unchecked")
        Map<String, Object> opProp = (Map<String, Object>) modelProps.get("operation");
        assertThat(visitProp).containsEntry("format", "uuid").doesNotContainKey("pattern");
        assertThat(opProp).containsEntry("pattern", "^[A-Za-z0-9_-]{1,32}$");

        // Raw schema on RegisteredTool stays intact for local validation
        var registered = registry.resolve(def.name()).orElseThrow();
        assertThat(registered.inputSchema()).containsKey("$schema");
    }
}
