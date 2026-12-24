package com.agentfoundry.knowledge.document;

import java.time.Instant;
import java.util.List;
import java.util.Map;

/** Sections preserve the location of each continuous piece of text (e.g. a PDF page). */
public record Document(String title, String sourceType, String sourceId, String version, Instant updatedAt,
                       String originalUrl, List<Section> sections, Map<String, String> metadata) {
    public Document {
        sections = List.copyOf(sections);
        metadata = Map.copyOf(metadata);
    }

    public record Section(String text, String location) {}
}
