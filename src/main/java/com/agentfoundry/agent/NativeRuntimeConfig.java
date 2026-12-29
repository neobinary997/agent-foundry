package com.agentfoundry.agent;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.ObjectMapper;

final class NativeRuntimeConfig {
    private NativeRuntimeConfig() {}

    static boolean lowReasoningEffort(ObjectMapper mapper, String config) {
        if (config == null || config.isBlank()) return false;
        try {
            var root = mapper.readTree(config);
            if (root.isObject()) {
                var effort = root.get("reasoningEffort");
                if (effort == null) return false;
                if (effort.isString() && "low".equals(effort.asString())) return true;
            }
        } catch (JacksonException ignored) {
            // Never expose raw configuration or parser errors.
        }
        throw new BizException(ErrorCode.BAD_REQUEST, "运行时配置须为 JSON 对象，reasoningEffort 仅支持 low 或省略");
    }
}
