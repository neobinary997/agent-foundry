package com.agentfoundry.knowledge.document;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;

import java.util.Locale;
import java.util.Map;

/** Canonical, immutable options shared by preview, persistence and indexing. */
public record ChunkingConfig(String strategy, int chunkSize, int chunkOverlap, Map<String, Object> options) {
    public static final String FIXED = "FIXED";
    public static final String RECURSIVE = "RECURSIVE";
    public static final String MARKDOWN = "MARKDOWN";

    public ChunkingConfig {
        if (chunkSize <= 0 || chunkSize > 5000 || chunkOverlap < 0 || chunkOverlap >= chunkSize) {
            throw invalid("分片大小必须大于重叠长度且不超过 5000，重叠长度不能为负");
        }
        strategy = strategy == null ? RECURSIVE : strategy.strip().toUpperCase(Locale.ROOT);
        options = normalize(strategy, options == null ? Map.of() : options);
    }

    public int effectiveSize(int maxInputTokens) {
        int size = Math.min(chunkSize, maxInputTokens);
        if (chunkOverlap >= size) {
            throw invalid("重叠长度必须小于分片长度与模型输入上限中的较小值");
        }
        return size;
    }

    private static Map<String, Object> normalize(String strategy, Map<String, Object> options) {
        Map<String, Object> normalized = switch (strategy) {
            case FIXED -> Map.of();
            case RECURSIVE -> {
                Object preset = options.getOrDefault("separatorPreset", "DEFAULT");
                if (!"DEFAULT".equals(preset) && !"PARAGRAPH".equals(preset)) {
                    throw invalid("请选择有效的分隔符预设");
                }
                yield Map.of("separatorPreset", preset);
            }
            case MARKDOWN -> {
                Object heading = options.getOrDefault("headingLevel", 6);
                if (!(heading instanceof Integer level) || level < 1 || level > 6) {
                    throw invalid("Markdown 标题层级必须为 1 到 6 的整数");
                }
                yield Map.of("headingLevel", level);
            }
            default -> throw invalid("不支持的分片策略");
        };
        if (!normalized.keySet().containsAll(options.keySet())) {
            throw invalid("当前分片策略包含未知选项");
        }
        return normalized;
    }

    private static BizException invalid(String message) {
        return new BizException(ErrorCode.BAD_REQUEST, message);
    }
}
