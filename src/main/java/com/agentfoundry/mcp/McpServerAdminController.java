package com.agentfoundry.mcp;

import com.agentfoundry.common.api.ToggleEnabledRequest;
import com.agentfoundry.operation.OperationRegistry;
import com.agentfoundry.auth.CurrentUser;
import com.agentfoundry.common.api.ApiResponse;
import jakarta.validation.Valid;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequestMapping("/api/admin/mcp-servers")
public class McpServerAdminController {

    private final McpServerAdminService mcpServerAdminService;
    private final OperationRegistry operationRegistry;

    public McpServerAdminController(McpServerAdminService mcpServerAdminService, OperationRegistry operationRegistry) {
        this.mcpServerAdminService = mcpServerAdminService;
        this.operationRegistry = operationRegistry;
    }

    @GetMapping(params = "summary=true")
    public ApiResponse<List<McpServerAdminService.Summary>> summaries(
            @RequestParam(name = "keyword", required = false) String keyword,
            @RequestParam(name = "transportType", required = false) String transportType,
            @RequestParam(name = "enabled", required = false) Boolean enabled
    ) {
        return ApiResponse.ok(mcpServerAdminService.summaries(keyword, transportType, enabled));
    }

    @GetMapping(params = {"compact=true", "summary!=true"})
    public ApiResponse<List<McpServerAdminService.ListItem>> compactList(
            @RequestParam(name = "keyword", required = false) String keyword,
            @RequestParam(name = "transportType", required = false) String transportType,
            @RequestParam(name = "enabled", required = false) Boolean enabled
    ) {
        return ApiResponse.ok(mcpServerAdminService.compactList(keyword, transportType, enabled));
    }

    @GetMapping
    public ApiResponse<List<McpServerView>> list(
            @RequestParam(name = "keyword", required = false) String keyword,
            @RequestParam(name = "transportType", required = false) String transportType,
            @RequestParam(name = "enabled", required = false) Boolean enabled
    ) {
        return ApiResponse.ok(mcpServerAdminService.list(keyword, transportType, enabled));
    }

    @GetMapping("/{id}")
    public ApiResponse<McpServerView> getById(@PathVariable("id") Long id) {
        return ApiResponse.ok(mcpServerAdminService.getById(id));
    }

    @PostMapping
    public ApiResponse<McpServerView> create(@Valid @RequestBody SaveMcpServerRequest request) {
        return ApiResponse.ok(mcpServerAdminService.create(request));
    }

    @PutMapping("/{id}")
    public ApiResponse<McpServerView> update(
            @PathVariable("id") Long id,
            @Valid @RequestBody SaveMcpServerRequest request
    ) {
        return ApiResponse.ok(mcpServerAdminService.update(id, request));
    }

    @PatchMapping("/{id}/enabled")
    public ApiResponse<McpServerView> toggleEnabled(
            @PathVariable("id") Long id,
            @Valid @RequestBody ToggleEnabledRequest request
    ) {
        return ApiResponse.ok(mcpServerAdminService.toggleEnabled(id, request.enabled()));
    }

    @PostMapping("/{id}/sync")
    public ApiResponse<McpSyncResult> syncTools(
            @AuthenticationPrincipal CurrentUser user,
            @PathVariable("id") Long id,
            @RequestHeader(name = "X-Operation-Id", required = false) String operationId
    ) {
        try (var operation = operationRegistry.register(user, operationId)) {
            return ApiResponse.ok(mcpServerAdminService.syncTools(id, operation.token()));
        }
    }

    @GetMapping("/{id}/binding-count")
    public ApiResponse<Long> bindingCount(@PathVariable("id") Long id) {
        return ApiResponse.ok(mcpServerAdminService.bindingCount(id));
    }

    @DeleteMapping("/{id}")
    public ApiResponse<Void> delete(@PathVariable("id") Long id) {
        mcpServerAdminService.delete(id);
        return ApiResponse.ok();
    }
}
