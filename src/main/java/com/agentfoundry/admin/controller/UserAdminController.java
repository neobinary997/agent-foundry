package com.agentfoundry.admin.controller;

import com.agentfoundry.admin.dto.CreateUserRequest;
import com.agentfoundry.admin.dto.PageResult;
import com.agentfoundry.admin.dto.ResetUserPasswordRequest;
import com.agentfoundry.admin.dto.ToggleEnabledRequest;
import com.agentfoundry.admin.dto.UpdateUserRequest;
import com.agentfoundry.admin.dto.UserView;
import com.agentfoundry.admin.service.UserAdminService;
import com.agentfoundry.auth.CurrentUser;
import com.agentfoundry.common.api.ApiResponse;
import jakarta.validation.Valid;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/admin/users")
public class UserAdminController {

    private final UserAdminService users;

    public UserAdminController(UserAdminService users) {
        this.users = users;
    }

    @GetMapping
    public ApiResponse<PageResult<UserView>> list(
            @RequestParam(name = "keyword", required = false) String keyword,
            @RequestParam(name = "role", required = false) String role,
            @RequestParam(name = "enabled", required = false) Boolean enabled,
            @RequestParam(name = "page", defaultValue = "1") int page,
            @RequestParam(name = "pageSize", defaultValue = "20") int pageSize) {
        return ApiResponse.ok(users.list(keyword, role, enabled, page, pageSize));
    }

    @PostMapping
    public ApiResponse<UserView> create(@Valid @RequestBody CreateUserRequest request) {
        return ApiResponse.ok(users.create(request));
    }

    @PutMapping("/{id}")
    public ApiResponse<UserView> update(@PathVariable("id") long id, @Valid @RequestBody UpdateUserRequest request) {
        return ApiResponse.ok(users.update(id, request));
    }

    @PatchMapping("/{id}/enabled")
    public ApiResponse<UserView> toggleEnabled(@PathVariable("id") long id, @AuthenticationPrincipal CurrentUser current,
                                                @Valid @RequestBody ToggleEnabledRequest request) {
        return ApiResponse.ok(users.toggleEnabled(id, current.id(), request.enabled()));
    }

    @PostMapping("/{id}/reset-password")
    public ApiResponse<Void> resetPassword(@PathVariable("id") long id,
                                          @Valid @RequestBody ResetUserPasswordRequest request) {
        users.resetPassword(id, request.temporaryPassword());
        return ApiResponse.ok();
    }
}
