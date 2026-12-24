package com.agentfoundry.knowledge.document;

import com.agentfoundry.knowledge.storage.FileStorage;
import org.springframework.stereotype.Component;

import java.time.ZoneOffset;
import java.util.Map;

@Component
public class UploadDocumentSource implements DocumentSource {
    private final FileStorage storage;
    private final DocumentParser parser;

    public UploadDocumentSource(FileStorage storage, DocumentParser parser) {
        this.storage = storage;
        this.parser = parser;
    }

    @Override
    public Document load(Input input) {
        return parse(input, storage.read(input.storageKey()));
    }

    public Document parse(Input input, byte[] bytes) {
        var sections = parser.parse(input.title(), bytes);
        return new Document(input.title(), "UPLOAD", input.sourceId(), input.version(),
                input.updatedAt() == null ? null : input.updatedAt().toInstant(ZoneOffset.UTC), null, sections, Map.of());
    }
}
