package com.agentfoundry.llm;

import java.util.Collection;
import java.util.Map;
import java.util.List;
import java.util.Optional;

public interface LlmModelDirectory {

    List<Long> findIdsByDisplayName(String lowerKeyword);

    Optional<ModelSummary> findModel(long modelId);

    Optional<ModelSummary> findModelForUpdate(long modelId);

    Map<Long, ModelSummary> findModelsByIds(Collection<Long> modelIds);

    ModelSummary requireEnabledEmbeddingModelForUpdate(long modelId);

    ResolvedEmbeddingModel resolveEnabledEmbeddingModel(long modelId);

    ResolvedChatModel resolveEnabledChatModel(long modelId, boolean requireTools);

    String checkChatModelReady(long modelId, boolean requireTools);
}
