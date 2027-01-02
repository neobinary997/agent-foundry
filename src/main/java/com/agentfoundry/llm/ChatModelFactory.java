package com.agentfoundry.llm;

import com.agentfoundry.model.LlmApiException;
import com.agentfoundry.model.LlmClientRegistry;
import com.agentfoundry.model.LlmProtocol;
import com.agentfoundry.model.LlmRequest;
import com.agentfoundry.runtime.api.ChatModel;
import com.agentfoundry.runtime.api.ModelException.Kind;
import com.agentfoundry.runtime.api.ModelException;
import com.agentfoundry.runtime.api.ToolChoice;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

@Component
public class ChatModelFactory {
    public record BoundModel(long modelId, Integer contextWindow, Integer maxOutputTokens,
                             boolean supportTools, ChatModel chat) {}

    private final DefaultLlmModelDirectory models;
    private final LlmClientRegistry clients;
    private final ModelAdmission admission;

    ChatModelFactory(DefaultLlmModelDirectory models, LlmClientRegistry clients,
                     @Value("${runtime.model-max-active}") int active,
                     @Value("${runtime.model-max-waiting}") int waiting) {
        this.models = models;
        this.clients = clients;
        this.admission = new ModelAdmission(active, waiting);
    }

    public BoundModel bind(long modelId, boolean requireTools, boolean lowEffort, boolean sensitive) {
        var model = models.resolveEnabledChatModel(modelId, requireTools);
        return new BoundModel(model.modelId(), model.contextWindow(), model.maxOutputTokens(), model.supportTools(),
                create(model, lowEffort, sensitive));
    }

    ChatModel create(ResolvedChatModel model, boolean lowEffort, boolean sensitive) {
        var client = clients.getClient(model.protocol());
        var effort = new AtomicBoolean(lowEffort && model.supportReasoning() && model.protocol() == LlmProtocol.OPENAI);
        int providerTimeout = model.timeoutSeconds() > 0 ? model.timeoutSeconds() : 120;
        return (request, handler, token) -> {
            boolean useLowEffort = effort.get();
            long start = System.nanoTime();
            try (var permit = admission.acquire(model.baseUrl(), request.deadlineNanos(), token)) {
                long admitted = System.nanoTime();
                long remaining = request.deadlineNanos() - admitted;
                if (remaining <= 0 || token.isCancelled()) {
                    throw new LlmApiException(0, false, "模型请求已停止");
                }
                long seconds = Math.ceilDiv(remaining, TimeUnit.SECONDS.toNanos(1));
                int timeout = (int) Math.min(providerTimeout, seconds);
                var bound = new LlmRequest(model.baseUrl(), model.apiKey(), model.extraHeaders(), model.modelCode(),
                        request.systemPrompt(), request.messages(), request.tools(), request.temperature(),
                        request.maxTokens(), timeout, request.toolChoice(), useLowEffort);
                if (handler != null) handler.onAdmitted(admitted - start, useLowEffort);
                return client.streamChat(bound, handler, token);
            } catch (LlmApiException ex) {
                Kind kind = ex.retryable() ? Kind.RETRYABLE : Kind.FAILED;
                int status = ex.statusCode();
                if (useLowEffort && ex.rejectsReasoningEffort()) {
                    effort.set(false);
                    kind = Kind.RETRY_WITH_DEFAULTS;
                } else if ((status == 400 || status == 422) && request.toolChoice() == ToolChoice.NONE) {
                    kind = Kind.UNSUPPORTED_TOOL_CHOICE;
                }
                String detail = sensitive ? "对话模型请求失败（状态码 " + status + "）"
                        : LlmApiException.sanitize(ex.safeMessage(), model.apiKey(), model.extraHeaders());
                throw new ModelException(kind, detail);
            }
        };
    }
}
