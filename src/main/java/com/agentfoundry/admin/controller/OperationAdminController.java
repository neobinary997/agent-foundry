package com.agentfoundry.admin.controller;

import com.agentfoundry.admin.service.OperationRegistry;
import com.agentfoundry.auth.CurrentUser;
import com.agentfoundry.common.api.ApiResponse;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

@RestController
@RequestMapping("/api/admin/operations")
public class OperationAdminController {

    private final OperationRegistry operationRegistry;

    public OperationAdminController(OperationRegistry operationRegistry) {
        this.operationRegistry = operationRegistry;
    }

    @PostMapping("/{operationId}/cancel")
    public ApiResponse<Map<String, Boolean>> cancel(
            @AuthenticationPrincipal CurrentUser user,
            @PathVariable("operationId") String operationId
    ) {
        boolean cancelled = operationRegistry.cancel(user.id(), operationId);
        return ApiResponse.ok(Map.of("cancelled", cancelled));
    }
}
