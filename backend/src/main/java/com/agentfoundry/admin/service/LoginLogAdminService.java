package com.agentfoundry.admin.service;

import com.agentfoundry.admin.dto.LoginLogView;
import com.agentfoundry.admin.dto.PageResult;
import com.agentfoundry.auth.UsernamePolicy;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.persistence.mapper.SysLoginLogMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.Locale;
import java.util.Set;

@Service
public class LoginLogAdminService {
    private static final Set<String> RESULTS = Set.of("SUCCESS", "FAILURE", "LOCKED");
    private final SysLoginLogMapper logs;

    public LoginLogAdminService(SysLoginLogMapper logs) {
        this.logs = logs;
    }

    @Transactional(readOnly = true)
    public PageResult<LoginLogView> list(Long userId, String username, String result, Instant from, Instant to,
                                         int page, int pageSize) {
        if (userId != null && userId <= 0) {
            throw badRequest("用户 ID 无效");
        }
        if (page < 1 || pageSize < 1 || pageSize > 100) {
            throw badRequest("分页参数无效");
        }
        if (from != null && to != null && !from.isBefore(to)) {
            throw badRequest("开始时间须早于结束时间");
        }
        String normalized = null;
        if (username != null && !username.isBlank()) {
            try {
                normalized = UsernamePolicy.normalize(username);
            } catch (IllegalArgumentException ex) {
                throw badRequest("账号格式无效");
            }
        }
        String normalizedResult = result == null || result.isBlank() ? null : result.strip().toUpperCase(Locale.ROOT);
        if (normalizedResult != null && !RESULTS.contains(normalizedResult)) {
            throw badRequest("登录结果无效");
        }
        LocalDateTime start;
        LocalDateTime end;
        try {
            start = from == null ? null : LocalDateTime.ofInstant(from, ZoneOffset.UTC);
            end = to == null ? null : LocalDateTime.ofInstant(to, ZoneOffset.UTC);
        } catch (java.time.DateTimeException ex) {
            throw badRequest("时间范围无效");
        }
        long total = logs.count(userId, normalized, normalizedResult, start, end);
        var items = logs.findPage(userId, normalized, normalizedResult, start, end, pageSize, (long) (page - 1) * pageSize)
                .stream().map(LoginLogView::from).toList();
        return new PageResult<>(items, total, page, pageSize);
    }

    private static BizException badRequest(String message) {
        return new BizException(ErrorCode.BAD_REQUEST, message);
    }
}
