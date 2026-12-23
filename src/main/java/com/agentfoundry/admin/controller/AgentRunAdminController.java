package com.agentfoundry.admin.controller;

import com.agentfoundry.admin.dto.AgentRunDetailView;
import com.agentfoundry.admin.dto.AgentRunView;
import com.agentfoundry.admin.dto.PageResult;
import com.agentfoundry.admin.service.AgentRunAdminService;
import com.agentfoundry.auth.CurrentUser;
import com.agentfoundry.common.api.ApiResponse;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/admin/runs")
public class AgentRunAdminController {

    private final AgentRunAdminService agentRunAdminService;

    public AgentRunAdminController(AgentRunAdminService agentRunAdminService) {
        this.agentRunAdminService = agentRunAdminService;
    }

    @GetMapping
    public ApiResponse<PageResult<AgentRunView>> list(
            @AuthenticationPrincipal CurrentUser user,
            @RequestParam(required = false) Long agentId,
            @RequestParam(required = false) Long channelId,
            @RequestParam(required = false) String status,
            @RequestParam(required = false) String sourceType,
            @RequestParam(defaultValue = "1") int page,
            @RequestParam(defaultValue = "20") int pageSize
    ) {
        return ApiResponse.ok(agentRunAdminService.list(user.id(), agentId, channelId, status, sourceType, page, pageSize));
    }

    @GetMapping("/{id}")
    public ApiResponse<AgentRunDetailView> getDetail(@PathVariable Long id, @AuthenticationPrincipal CurrentUser user) {
        return ApiResponse.ok(agentRunAdminService.getDetail(id, user.id()));
    }
}
