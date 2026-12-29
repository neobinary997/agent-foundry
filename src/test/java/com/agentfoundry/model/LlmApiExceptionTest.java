package com.agentfoundry.model;

import org.junit.jupiter.api.Test;

import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;

class LlmApiExceptionTest {
    @Test
    void redactsOverlappingKeysAndHeadersBeforeTruncatingTheError() {
        var headers = Map.of("X-Version", "1", "X-Auth", "left-part", "X-Token", "part-right");
        var detail = "denied sk-abc1xyz and left-part-right, again sk-abc1xyz";
        assertThat(LlmApiException.sanitize(detail, "sk-abc1xyz", headers))
                .isEqualTo("denied [REDACTED] and [REDACTED], again [REDACTED]");

        var prefix = "a".repeat(495);
        assertThat(LlmApiException.sanitize(prefix + "sk-abc1xyz", "sk-abc1xyz", headers))
                .startsWith(prefix).doesNotContain("sk-abc").hasSize(503);
    }

    @Test
    void preservesOrdinaryErrorDetailsAndSkipsBlankCredentials() {
        assertThat(LlmApiException.sanitize("unsupported reasoning_effort", null, Map.of("X-Blank", " ")))
                .isEqualTo("unsupported reasoning_effort");
        assertThat(LlmApiException.sanitize("  ", "secret", Map.of())).isEqualTo("模型接口调用失败");
    }
}
