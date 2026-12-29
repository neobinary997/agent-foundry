package com.agentfoundry.session;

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
    public ApiResponse<AgentRunAdminService.RunPage> list(
            @AuthenticationPrincipal CurrentUser user,
            @RequestParam(name = "agentId", required = false) Long agentId,
            @RequestParam(name = "channelId", required = false) Long channelId,
            @RequestParam(name = "status", required = false) String status,
            @RequestParam(name = "sourceType", required = false) String sourceType,
            @RequestParam(name = "page", defaultValue = "1") int page,
            @RequestParam(name = "pageSize", defaultValue = "20") int pageSize,
            @RequestParam(required = false) Long beforeId,
            @RequestParam(defaultValue = "true") boolean includeTotal
    ) {
        return ApiResponse.ok(agentRunAdminService.page(user.id(), agentId, channelId, status, sourceType,
                page, pageSize, beforeId, includeTotal));
    }

    @GetMapping(params = "countOnly=true")
    public ApiResponse<Long> count(@AuthenticationPrincipal CurrentUser user,
                                   @RequestParam(required = false) Long agentId,
                                   @RequestParam(required = false) Long channelId,
                                   @RequestParam(required = false) String status,
                                   @RequestParam(required = false) String sourceType) {
        return ApiResponse.ok(agentRunAdminService.count(user.id(), agentId, channelId, status, sourceType));
    }

    @GetMapping("/{id}")
    public ApiResponse<AgentRunDetailView> getDetail(@PathVariable("id") Long id, @AuthenticationPrincipal CurrentUser user) {
        return ApiResponse.ok(agentRunAdminService.getDetail(id, user.id()));
    }
}
