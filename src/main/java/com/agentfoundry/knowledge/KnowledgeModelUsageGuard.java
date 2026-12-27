package com.agentfoundry.knowledge;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.llm.ModelUsageGuard;
import org.springframework.stereotype.Component;

@Component
class KnowledgeModelUsageGuard implements ModelUsageGuard {

    private final KnowledgeMapper mapper;

    KnowledgeModelUsageGuard(KnowledgeMapper mapper) {
        this.mapper = mapper;
    }

    @Override
    public void ensureCanDelete(long modelId) {
        if (mapper.countModelReferences(modelId) > 0) {
            throw new BizException(ErrorCode.CONFLICT, "该模型被知识库或重建任务引用，请先解除引用");
        }
    }

    @Override
    public void ensureCanMutateEmbedding(long modelId, boolean providerChanged) {
        if (mapper.countModelReferences(modelId) > 0) {
            String message = providerChanged
                    ? "该厂商的向量模型已被知识库引用，请创建新厂商并重建索引后再切换地址"
                    : "向量模型已被知识库引用，请创建新模型并在知识库中重建索引";
            throw new BizException(ErrorCode.CONFLICT, message);
        }
    }
}
