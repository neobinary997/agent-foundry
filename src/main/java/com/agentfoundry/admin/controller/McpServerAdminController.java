package com.agentfoundry.admin.controller;

import com.agentfoundry.admin.dto.McpServerView;
import com.agentfoundry.admin.dto.McpSyncResult;
import com.agentfoundry.admin.dto.SaveMcpServerRequest;
import com.agentfoundry.admin.dto.ToggleEnabledRequest;
import com.agentfoundry.admin.service.McpServerAdminService;
import com.agentfoundry.common.api.ApiResponse;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequestMapping("/api/admin/mcp-servers")
public class McpServerAdminController {

    private final McpServerAdminService mcpServerAdminService;

    public McpServerAdminController(McpServerAdminService mcpServerAdminService) {
        this.mcpServerAdminService = mcpServerAdminService;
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
    public ApiResponse<McpSyncResult> syncTools(@PathVariable("id") Long id) {
        return ApiResponse.ok(mcpServerAdminService.syncTools(id));
    }

    @DeleteMapping("/{id}")
    public ApiResponse<Void> delete(@PathVariable("id") Long id) {
        mcpServerAdminService.delete(id);
        return ApiResponse.ok();
    }
}
