package com.agentfoundry.knowledge.document;

import java.util.function.Consumer;

final class RecursiveChunker implements ChunkingStrategy {
    @Override
    public void split(Document document, ChunkingConfig config, int effectiveSize, Consumer<DocumentChunk> output) {
        boolean paragraphsOnly = "PARAGRAPH".equals(config.options().get("separatorPreset"));
        for (Document.Section section : document.sections()) {
            splitSection(section.text(), section.location(), 1, effectiveSize, config.chunkOverlap(), paragraphsOnly, output);
        }
    }

    static void splitSection(String text, String location, int firstLine, int size, int overlap,
                             boolean paragraphsOnly, Consumer<DocumentChunk> output) {
        if (text.isBlank()) return;
        int[] points = text.codePoints().toArray();
        var window = new Window(points, location, firstLine, size, overlap, output);
        window.partition(0, points.length, 0, paragraphsOnly ? 2 : 5);
        window.emit(points.length);
    }

    /** A single forward-moving window merges adjacent pieces without crossing a section boundary. */
    private static final class Window {
        final int[] text;
        final String location;
        final int size;
        final int overlap;
        final Consumer<DocumentChunk> output;
        int start;
        int line;
        int nextContent;

        Window(int[] text, String location, int firstLine, int size, int overlap, Consumer<DocumentChunk> output) {
            this.text = text;
            this.location = location;
            this.line = firstLine;
            this.size = size;
            this.overlap = overlap;
            this.output = output;
        }

        void partition(int from, int to, int level, int levels) {
            if (to - from <= size) {
                // Keep a whole sentence/paragraph together, shortening overlap if necessary.
                if (to - start > size) {
                    emit(from);
                    advance(Math.max(from - overlap, to - size));
                }
                return;
            }
            if (level == levels) {
                if (from - start > overlap) {
                    emit(from);
                    advance(from - overlap);
                }
                while (to - start > size) {
                    emit(start + size);
                    advance(start + size - overlap);
                }
                return;
            }
            int piece = from;
            for (int i = from; i < to; i++) {
                if (boundary(i, from, level)) {
                    partition(piece, i + 1, level + 1, levels);
                    piece = i + 1;
                }
            }
            if (piece < to) partition(piece, to, level + 1, levels);
        }

        private boolean boundary(int i, int from, int level) {
            return switch (level) {
                case 0 -> text[i] == '\n' && endsBlankLine(i, from);
                case 1 -> text[i] == '\n';
                case 2 -> "。！？.!?".indexOf(text[i]) >= 0;
                case 3 -> text[i] == '，' || text[i] == ',';
                default -> Character.isWhitespace(text[i]);
            };
        }

        private boolean endsBlankLine(int i, int from) {
            for (int j = i - 1; j >= from; j--) {
                if (text[j] == '\n') return true;
                if (!Character.isWhitespace(text[j])) break;
            }
            return false;
        }

        private void advance(int next) {
            while (start < next) if (text[start++] == '\n') line++;
        }

        void emit(int end) {
            // A run of whitespace after the overlap must not emit the same text again.
            while (nextContent < end && Character.isWhitespace(text[nextContent])) nextContent++;
            if (nextContent >= end) return;
            nextContent = end;
            String content = new String(text, start, end - start).strip();
            output.accept(new DocumentChunk(content, location == null ? "第 " + line + " 段" : location));
        }
    }
}
