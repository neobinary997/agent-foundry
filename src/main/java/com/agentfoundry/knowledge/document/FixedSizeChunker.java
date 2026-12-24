package com.agentfoundry.knowledge.document;

import java.util.function.Consumer;

final class FixedSizeChunker implements ChunkingStrategy {
    @Override
    public void split(Document doc, ChunkingConfig config, int chunkSize, Consumer<DocumentChunk> output) {
        int overlap = config.chunkOverlap();
        for (Document.Section section : doc.sections()) {
            int[] text = section.text().codePoints().toArray();
            int paragraph = 1;
            int nonBlank = 0;
            for (int start = 0; start < text.length;) {
                int end = Math.min(start + chunkSize, text.length);
                if (end < text.length) {
                    // Prefer a nearby line break, but always advance beyond the overlap.
                    int minEnd = start + Math.max(chunkSize / 2, overlap + 1);
                    for (int i = end; i >= minEnd; i--) {
                        if (text[i - 1] == '\n') {
                            end = i;
                            break;
                        }
                    }
                }
                // Avoid repeatedly allocating and trimming almost identical blank windows.
                nonBlank = Math.max(start, nonBlank);
                while (nonBlank < end && Character.isWhitespace(text[nonBlank])) nonBlank++;
                if (nonBlank < end) {
                    String content = new String(text, nonBlank, end - nonBlank).stripTrailing();
                    String location = section.location() == null ? "第 " + paragraph + " 段" : section.location();
                    output.accept(new DocumentChunk(content, location));
                }
                if (end == text.length) break;
                int next = end - overlap;
                for (int i = start; i < next; i++) if (text[i] == '\n') paragraph++;
                start = next;
            }
        }
    }
}
