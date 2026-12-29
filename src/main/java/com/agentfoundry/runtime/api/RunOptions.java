package com.agentfoundry.runtime.api;

import java.math.BigDecimal;

public record RunOptions(int maxSteps, int runTimeoutSeconds, int toolResultMaxChars,
                         int contextWindow, Integer maxTokens, BigDecimal temperature) {
    public static final int DEFAULT_CONTEXT_WINDOW = 65_536;
    public static final RunOptions DEFAULT = new RunOptions(10, 180, 8000, DEFAULT_CONTEXT_WINDOW, null, null);

    public RunOptions {
        if (maxSteps <= 0 || runTimeoutSeconds <= 0 || toolResultMaxChars <= 0 || contextWindow <= 0) {
            throw new IllegalArgumentException("运行步数、时限和上下文限制必须为正数");
        }
    }
}
