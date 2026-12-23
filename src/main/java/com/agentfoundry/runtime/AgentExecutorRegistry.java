package com.agentfoundry.runtime;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import org.springframework.stereotype.Component;

import java.util.EnumMap;
import java.util.List;
import java.util.Map;

@Component
public class AgentExecutorRegistry {

    private final Map<AgentRuntimeType, AgentExecutor> executors = new EnumMap<>(AgentRuntimeType.class);

    public AgentExecutorRegistry(List<AgentExecutor> executorList) {
        if (executorList != null) {
            for (AgentExecutor executor : executorList) {
                executors.put(executor.runtimeType(), executor);
            }
        }
    }

    public AgentExecutor getExecutor(AgentRuntimeType runtimeType) {
        AgentExecutor executor = executors.get(runtimeType);
        if (executor == null) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "暂不支持的执行引擎类型: " + runtimeType);
        }
        return executor;
    }
}
