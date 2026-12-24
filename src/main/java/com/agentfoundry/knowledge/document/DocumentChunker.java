package com.agentfoundry.knowledge.document;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import org.springframework.stereotype.Component;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.function.Consumer;

@Component
public class DocumentChunker {
    private final Map<String, ChunkingStrategy> strategies = Map.of(
            ChunkingConfig.FIXED, new FixedSizeChunker(),
            ChunkingConfig.RECURSIVE, new RecursiveChunker(),
            ChunkingConfig.MARKDOWN, new MarkdownChunker()
    );

    public List<DocumentChunk> split(Document doc, int chunkSize, int overlap) {
        return split(doc, new ChunkingConfig(ChunkingConfig.FIXED, chunkSize, overlap, Map.of()), chunkSize);
    }

    public List<DocumentChunk> split(Document doc, ChunkingConfig config, int maxInputTokens) {
        var output = new Collector();
        strategies.get(config.strategy()).split(doc, config, config.effectiveSize(maxInputTokens), output);
        if (output.chunks.isEmpty()) throw new BizException(ErrorCode.BAD_REQUEST, "文档无可用正文");
        return output.chunks;
    }

    private static final class Collector implements Consumer<DocumentChunk> {
        private final List<DocumentChunk> chunks = new ArrayList<>();
        private long totalChars;

        @Override
        public void accept(DocumentChunk chunk) {
            if (chunk.content().isBlank()) return;
            totalChars += chunk.content().length();
            if (chunks.size() >= 10000 || totalChars > 4_000_000) {
                throw new BizException(ErrorCode.BAD_REQUEST, "分片过多，请调大分片长度或拆分文档");
            }
            chunks.add(chunk);
        }
    }
}
