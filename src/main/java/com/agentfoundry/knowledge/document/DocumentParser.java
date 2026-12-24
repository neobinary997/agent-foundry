package com.agentfoundry.knowledge.document;

import java.util.List;

public interface DocumentParser {
    List<Document.Section> parse(String filename, byte[] bytes);
}
