package com.agentfoundry.admin.controller;

import com.agentfoundry.admin.dto.AgentMcpBindingItem;
import com.agentfoundry.admin.dto.AgentView;
import com.agentfoundry.admin.dto.SaveAgentRequest;
import com.agentfoundry.admin.dto.ToggleEnabledRequest;
import com.agentfoundry.admin.service.AgentAdminService;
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
@RequestMapping("/api/admin/agents")
public class AgentAdminController {

    private final AgentAdminService agentAdminService;

    public AgentAdminController(AgentAdminService agentAdminService) {
        this.agentAdminService = agentAdminService;
    }

    @GetMapping
    public ApiResponse<List<AgentView>> list(
            @RequestParam(name = "keyword", required = false) String keyword,
            @RequestParam(name = "enabled", required = false) Boolean enabled
    ) {
        return ApiResponse.ok(agentAdminService.list(keyword, enabled));
    }

    @GetMapping("/{id}")
    public ApiResponse<AgentView> getById(@PathVariable("id") Long id) {
        return ApiResponse.ok(agentAdminService.getById(id));
    }

    @PostMapping
    public ApiResponse<AgentView> create(@Valid @RequestBody SaveAgentRequest request) {
        return ApiResponse.ok(agentAdminService.create(request));
    }

    @PutMapping("/{id}")
    public ApiResponse<AgentView> update(
            @PathVariable("id") Long id,
            @Valid @RequestBody SaveAgentRequest request
    ) {
        return ApiResponse.ok(agentAdminService.update(id, request));
    }

    @PutMapping("/{id}/mcp-bindings")
    public ApiResponse<AgentView> updateMcpBindings(
            @PathVariable("id") Long id,
            @RequestBody List<AgentMcpBindingItem> bindings
    ) {
        return ApiResponse.ok(agentAdminService.updateMcpBindings(id, bindings));
    }

    @PatchMapping("/{id}/enabled")
    public ApiResponse<AgentView> toggleEnabled(
            @PathVariable("id") Long id,
            @Valid @RequestBody ToggleEnabledRequest request
    ) {
        return ApiResponse.ok(agentAdminService.toggleEnabled(id, request.enabled()));
    }

    @DeleteMapping("/{id}")
    public ApiResponse<Void> delete(@PathVariable("id") Long id) {
        agentAdminService.delete(id);
        return ApiResponse.ok();
    }
}
