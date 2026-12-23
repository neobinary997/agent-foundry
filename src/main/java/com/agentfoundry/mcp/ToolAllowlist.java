package com.agentfoundry.mcp;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.util.List;

public final class ToolAllowlist {
    private static final Logger log = LoggerFactory.getLogger(ToolAllowlist.class);

    private ToolAllowlist() {}

    // Only SQL NULL grants access to all tools, including after an admin round trip.
    public static List<String> parse(ObjectMapper mapper, String json) {
        if (json == null) {
            return null;
        }
        try {
            JsonNode names = mapper.readTree(json);
            if (names.isArray() && names.valueStream().allMatch(name -> name.isString() && !name.asString().isBlank())) {
                return names.valueStream().map(JsonNode::asString).toList();
            }
            log.warn("Invalid tool allowlist, disabling tools for this binding");
        } catch (JacksonException ex) {
            log.warn("Unreadable tool allowlist, disabling tools for this binding: {}", ex.getClass().getSimpleName());
        }
        return List.of();
    }
}
