package com.agentfoundry.knowledge.document;

import java.util.Arrays;
import java.util.Locale;
import java.util.Objects;
import java.util.function.Consumer;
import java.util.stream.Collectors;

final class MarkdownChunker implements ChunkingStrategy {
    @Override
    public void split(Document document, ChunkingConfig config, int effectiveSize, Consumer<DocumentChunk> output) {
        boolean markdown = "md".equalsIgnoreCase(document.metadata().get("format"))
                || (document.title() != null && document.title().toLowerCase(Locale.ROOT).endsWith(".md"));
        int depth = markdown ? (int) config.options().get("headingLevel") : 0;
        for (Document.Section section : document.sections()) {
            if (depth == 0) {
                RecursiveChunker.splitSection(section.text(), section.location(), 1, effectiveSize,
                        config.chunkOverlap(), false, output);
            } else {
                splitHeadings(section, depth, effectiveSize, config.chunkOverlap(), output);
            }
        }
    }

    private void splitHeadings(Document.Section section, int depth, int size, int overlap, Consumer<DocumentChunk> output) {
        String text = section.text();
        String[] path = new String[depth];
        String location = section.location();
        int start = 0;
        int firstLine = 1;
        char fence = 0;
        int fenceWidth = 0;
        for (int line = 1, offset = 0; offset < text.length(); line++) {
            int newline = text.indexOf('\n', offset);
            int end = newline < 0 ? text.length() : newline;
            int marker = offset;
            while (marker < end && text.charAt(marker) == ' ') marker++;
            if (marker < end && marker - offset <= 3) {
                char ch = text.charAt(marker);
                int after = marker + 1;
                while (after < end && text.charAt(after) == ch) after++;
                int width = after - marker;
                if (fence != 0) {
                    if (ch == fence && width >= fenceWidth && text.substring(after, end).isBlank()) fence = 0;
                } else if ((ch == '`' || ch == '~') && width >= 3) {
                    fence = ch;
                    fenceWidth = width;
                } else if (ch == '#' && width <= depth && (after == end || Character.isWhitespace(text.charAt(after)))) {
                    RecursiveChunker.splitSection(text.substring(start, offset), location, firstLine, size, overlap, false, output);
                    Arrays.fill(path, width, depth, null);
                    path[width - 1] = heading(text.substring(after, end));
                    String headings = Arrays.stream(path).filter(Objects::nonNull).collect(Collectors.joining(" > "));
                    location = (section.location() == null ? "第 " + line + " 段" : section.location()) + " · " + headings;
                    start = offset;
                    firstLine = line;
                }
            }
            offset = end + 1;
        }
        RecursiveChunker.splitSection(text.substring(start), location, firstLine, size, overlap, false, output);
    }

    private String heading(String line) {
        String title = line.strip();
        // Keep the full header in the body but bound its repeated contribution to source metadata.
        int length = title.codePointCount(0, title.length());
        return length > 120 ? title.substring(0, title.offsetByCodePoints(0, 120)) + "…" : title;
    }
}
