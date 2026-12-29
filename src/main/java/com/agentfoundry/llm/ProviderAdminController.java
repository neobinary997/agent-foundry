package com.agentfoundry.llm;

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
@RequestMapping("/api/admin/providers")
public class ProviderAdminController {

    private final ProviderAdminService providerAdminService;
    private final OperationRegistry operationRegistry;

    public ProviderAdminController(ProviderAdminService providerAdminService, OperationRegistry operationRegistry) {
        this.providerAdminService = providerAdminService;
        this.operationRegistry = operationRegistry;
    }

    @GetMapping(params = "summary=true")
    public ApiResponse<List<ProviderAdminService.Summary>> summaries(
            @RequestParam(name = "keyword", required = false) String keyword,
            @RequestParam(name = "protocol", required = false) String protocol,
            @RequestParam(name = "enabled", required = false) Boolean enabled
    ) {
        return ApiResponse.ok(providerAdminService.summaries(keyword, protocol, enabled));
    }

    @GetMapping
    public ApiResponse<List<ProviderView>> list(
            @RequestParam(name = "keyword", required = false) String keyword,
            @RequestParam(name = "protocol", required = false) String protocol,
            @RequestParam(name = "enabled", required = false) Boolean enabled
    ) {
        return ApiResponse.ok(providerAdminService.list(keyword, protocol, enabled));
    }

    @GetMapping("/{id}")
    public ApiResponse<ProviderView> getById(@PathVariable("id") Long id) {
        return ApiResponse.ok(providerAdminService.getById(id));
    }

    @PostMapping
    public ApiResponse<ProviderView> create(@Valid @RequestBody CreateProviderRequest request) {
        return ApiResponse.ok(providerAdminService.create(request));
    }

    @PutMapping("/{id}")
    public ApiResponse<ProviderView> update(
            @PathVariable("id") Long id,
            @Valid @RequestBody UpdateProviderRequest request
    ) {
        return ApiResponse.ok(providerAdminService.update(id, request));
    }

    @PatchMapping("/{id}/enabled")
    public ApiResponse<ProviderView> toggleEnabled(
            @PathVariable("id") Long id,
            @Valid @RequestBody ToggleEnabledRequest request
    ) {
        return ApiResponse.ok(providerAdminService.toggleEnabled(id, request.enabled()));
    }

    @DeleteMapping("/{id}")
    public ApiResponse<Void> delete(@PathVariable("id") Long id) {
        providerAdminService.delete(id);
        return ApiResponse.ok();
    }

    @PostMapping("/{id}/test")
    public ApiResponse<ProviderTestResult> testConnectivity(
            @AuthenticationPrincipal CurrentUser user,
            @PathVariable("id") Long id,
            @RequestHeader(name = "X-Operation-Id", required = false) String operationId,
            @RequestBody(required = false) TestProviderRequest request
    ) {
        try (var operation = operationRegistry.register(user, operationId)) {
            return ApiResponse.ok(providerAdminService.testConnectivity(id, request, operation.token()));
        }
    }
}
