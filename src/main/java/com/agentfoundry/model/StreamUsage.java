package com.agentfoundry.model;

import com.agentfoundry.runtime.api.LlmResponse;
import com.agentfoundry.runtime.api.TokenUsage;
import tools.jackson.databind.JsonNode;

/** Streaming usage frames update cumulative counters. Missing fields never erase earlier values. */
final class StreamUsage {
    private Integer input;
    private Integer output;
    private Integer read;
    private Integer write;
    private boolean separateCache;

    void openAi(JsonNode usage) {
        if (!usage.isObject()) return;
        input = counter(usage.path("prompt_tokens"), input);
        output = counter(usage.path("completion_tokens"), output);
        var details = usage.path("prompt_tokens_details");
        read = counter(details.hasNonNull("cached_tokens") ? details.path("cached_tokens")
                : usage.path("prompt_cache_hit_tokens"), read);
    }

    void anthropic(JsonNode usage) {
        if (!usage.isObject()) return;
        separateCache = true;
        input = counter(usage.path("input_tokens"), input);
        output = counter(usage.path("output_tokens"), output);
        read = counter(usage.path("cache_read_input_tokens"), read);
        write = counter(usage.path("cache_creation_input_tokens"), write);
    }

    private static Integer counter(JsonNode value, Integer previous) {
        if (value.isMissingNode() || value.isNull()) return previous;
        int count = value.asInt(Integer.MIN_VALUE);
        if (count == Integer.MIN_VALUE) return previous;
        return count;
    }

    LlmResponse.ReportedUsage reported() {
        return new LlmResponse.ReportedUsage(input, output, read, write);
    }

    TokenUsage normalized() {
        int total = zero(input) + (separateCache ? zero(read) + zero(write) : 0);
        return new TokenUsage(total, zero(output), zero(read));
    }

    private static int zero(Integer value) {
        return value == null ? 0 : value;
    }
}
