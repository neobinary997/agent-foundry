package com.agentfoundry.admin.controller;

import com.agentfoundry.admin.dto.ChannelView;
import com.agentfoundry.admin.dto.InboxView;
import com.agentfoundry.admin.dto.PageResult;
import com.agentfoundry.admin.dto.SaveChannelRequest;
import com.agentfoundry.admin.dto.ToggleChannelRequest;
import com.agentfoundry.admin.service.ChannelAdminService;
import com.agentfoundry.channel.ChannelInboxService;
import com.agentfoundry.common.api.ApiResponse;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.*;

import java.util.List;

@RestController
@RequestMapping("/api/admin/channels")
public class ChannelAdminController {
    private final ChannelAdminService channels;
    private final ChannelInboxService inbox;

    public ChannelAdminController(ChannelAdminService channels, ChannelInboxService inbox) {
        this.channels = channels;
        this.inbox = inbox;
    }

    @GetMapping
    public ApiResponse<List<ChannelView>> list(@RequestParam(name = "keyword", required = false) String keyword,
                                                @RequestParam(name = "enabled", required = false) Boolean enabled) {
        return ApiResponse.ok(channels.list(keyword, enabled));
    }

    @GetMapping("/{id}")
    public ApiResponse<ChannelView> get(@PathVariable("id") Long id) {
        return ApiResponse.ok(channels.getById(id));
    }

    @PostMapping
    public ApiResponse<ChannelView> create(@Valid @RequestBody SaveChannelRequest request) {
        return ApiResponse.ok(channels.create(request));
    }

    @PutMapping("/{id}")
    public ApiResponse<ChannelView> update(@PathVariable("id") Long id, @Valid @RequestBody SaveChannelRequest request) {
        return ApiResponse.ok(channels.update(id, request));
    }

    @PatchMapping("/{id}/enabled")
    public ApiResponse<ChannelView> toggle(@PathVariable("id") Long id, @Valid @RequestBody ToggleChannelRequest request) {
        return ApiResponse.ok(channels.toggleEnabled(id, request.enabled(), request.pendingAction()));
    }

    @PostMapping("/{id}/restart")
    public ApiResponse<ChannelView> restart(@PathVariable("id") Long id) {
        return ApiResponse.ok(channels.restart(id));
    }

    @DeleteMapping("/{id}")
    public ApiResponse<Void> delete(@PathVariable("id") Long id) {
        channels.delete(id);
        return ApiResponse.ok();
    }

    @GetMapping("/{id}/inbox")
    public ApiResponse<PageResult<InboxView>> inbox(@PathVariable("id") Long id,
            @RequestParam(name = "status", required = false) String status,
            @RequestParam(name = "page", defaultValue = "1") int page,
            @RequestParam(name = "pageSize", defaultValue = "20") int pageSize) {
        return ApiResponse.ok(channels.listInbox(id, status, page, pageSize));
    }

    @PostMapping("/{id}/inbox/replay")
    public ApiResponse<Integer> replay(@PathVariable("id") Long id) {
        return ApiResponse.ok(inbox.replay(id));
    }

    @PostMapping("/{id}/inbox/ignore")
    public ApiResponse<Integer> ignore(@PathVariable("id") Long id) {
        return ApiResponse.ok(inbox.ignore(id));
    }
}
