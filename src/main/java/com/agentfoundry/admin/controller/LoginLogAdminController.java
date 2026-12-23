package com.agentfoundry.admin.controller;

import com.agentfoundry.admin.dto.LoginLogView;
import com.agentfoundry.admin.dto.PageResult;
import com.agentfoundry.admin.service.LoginLogAdminService;
import com.agentfoundry.common.api.ApiResponse;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.time.Instant;
import java.time.format.DateTimeParseException;

@RestController
@RequestMapping("/api/admin/login-logs")
public class LoginLogAdminController {
    private final LoginLogAdminService logs;

    public LoginLogAdminController(LoginLogAdminService logs) {
        this.logs = logs;
    }

    @GetMapping
    public ApiResponse<PageResult<LoginLogView>> list(
            @RequestParam(name = "userId", required = false) Long userId,
            @RequestParam(name = "username", required = false) String username,
            @RequestParam(name = "result", required = false) String result,
            @RequestParam(name = "from", required = false) String from,
            @RequestParam(name = "to", required = false) String to,
            @RequestParam(name = "page", defaultValue = "1") int page,
            @RequestParam(name = "pageSize", defaultValue = "20") int pageSize) {
        return ApiResponse.ok(logs.list(userId, username, result, parseTime(from), parseTime(to), page, pageSize));
    }

    private static Instant parseTime(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        try {
            return Instant.parse(value);
        } catch (DateTimeParseException ex) {
            throw new BizException(ErrorCode.BAD_REQUEST, "时间格式无效");
        }
    }
}
