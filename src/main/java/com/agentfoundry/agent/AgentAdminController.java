package com.agentfoundry.agent;

import com.agentfoundry.common.api.ToggleEnabledRequest;
import com.agentfoundry.common.api.ApiResponse;
import com.agentfoundry.common.api.PageResult;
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

    @GetMapping(params = "summary=true")
    public ApiResponse<List<AgentAdminService.Summary>> summaries(
            @RequestParam(name = "keyword", required = false) String keyword,
            @RequestParam(name = "enabled", required = false) Boolean enabled
    ) {
        return ApiResponse.ok(agentAdminService.summaries(keyword, enabled));
    }

    @GetMapping(params = {"page", "summary!=true"})
    public ApiResponse<PageResult<AgentView>> page(
            @RequestParam(name = "keyword", required = false) String keyword,
            @RequestParam(name = "enabled", required = false) Boolean enabled,
            @RequestParam(name = "page") int page,
            @RequestParam(name = "pageSize", defaultValue = "20") int pageSize
    ) {
        return ApiResponse.ok(agentAdminService.page(keyword, enabled, page, pageSize));
    }

    @GetMapping
    public ApiResponse<List<AgentView>> list(
            @RequestParam(name = "keyword", required = false) String keyword,
            @RequestParam(name = "enabled", required = false) Boolean enabled
    ) {
        return ApiResponse.ok(agentAdminService.list(keyword, enabled));
    }

    @GetMapping(value = "/{id}", params = "bindingsOnly=true")
    public ApiResponse<List<AgentMcpBindingView>> bindings(@PathVariable("id") Long id) {
        return ApiResponse.ok(agentAdminService.bindings(id));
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

    @GetMapping("/{id}/binding-count")
    public ApiResponse<Long> bindingCount(@PathVariable("id") Long id) {
        return ApiResponse.ok(agentAdminService.bindingCount(id));
    }

    @DeleteMapping("/{id}")
    public ApiResponse<Void> delete(@PathVariable("id") Long id) {
        agentAdminService.delete(id);
        return ApiResponse.ok();
    }
}
