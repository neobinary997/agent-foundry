package com.agentfoundry.knowledge;

import com.agentfoundry.knowledge.document.DocumentChunk;


import java.util.ArrayList;
import java.util.List;

public record ChunkPreview(List<Item> items, int total, int page, int pageSize, int minLength,
                           int maxLength, double averageLength, List<Bucket> distribution,
                           int effectiveSize, String previewToken, String previewId) {
    public record Item(int chunkIndex, String content, String location, int charCount) {}
    public record Bucket(String label, int count) {}

    /** Statistics always describe the complete document, never just the requested page. */
    static ChunkPreview snapshot(List<DocumentChunk> chunks, int effectiveSize, String token, String previewId) {
        var items = new ArrayList<Item>(chunks.size());
        int min = Integer.MAX_VALUE;
        int max = 0;
        long totalChars = 0;
        int[] counts = new int[5];
        for (int i = 0; i < chunks.size(); i++) {
            DocumentChunk chunk = chunks.get(i);
            int length = chunk.content().codePointCount(0, chunk.content().length());
            min = Math.min(min, length);
            max = Math.max(max, length);
            totalChars += length;
            counts[length <= 200 ? 0 : length <= 500 ? 1 : length <= 800 ? 2 : length <= 1200 ? 3 : 4]++;
            items.add(new Item(i, chunk.content(), chunk.location(), length));
        }
        var buckets = List.of(new Bucket("1–200", counts[0]), new Bucket("201–500", counts[1]),
                new Bucket("501–800", counts[2]), new Bucket("801–1200", counts[3]), new Bucket("1201+", counts[4]));
        return new ChunkPreview(List.copyOf(items), chunks.size(), 1, chunks.size(), min, max,
                (double) totalChars / chunks.size(), buckets, effectiveSize, token, previewId);
    }

    ChunkPreview page(int number, int size) {
        int offset = (int) Math.min((long) (number - 1) * size, total);
        var slice = List.copyOf(items.subList(offset, Math.min(offset + size, total)));
        return new ChunkPreview(slice, total, number, size, minLength, maxLength, averageLength,
                distribution, effectiveSize, previewToken, previewId);
    }
}
