package dev.opspilot;

import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.regex.Pattern;

record SqlShape(String fingerprint, String template) {
    // The lab executes prepared SELECT statements. Reject unsupported dialects
    // rather than guessing where a literal ends (e.g. dollar quotes or escapes).
    private static final Pattern TOKEN = Pattern.compile(
            "'(?:''|[^'\\\\])*'|(?:[0-9]+(?:\\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)|[A-Za-z_][A-Za-z_0-9]*|[?=(),.*<>]|\\s+");

    static SqlShape of(String sql) {
        var tokens = TOKEN.matcher(sql);
        var shape = new StringJoiner(" ");
        int offset = 0;
        while (tokens.find()) {
            if (tokens.start() != offset) return new SqlShape("other", null);
            offset = tokens.end();
            String token = tokens.group();
            if (token.isBlank()) continue;
            if (token.startsWith("'") || Character.isDigit(token.charAt(0))
                    || token.equalsIgnoreCase("true") || token.equalsIgnoreCase("false")
                    || token.equalsIgnoreCase("null")) token = "?";
            shape.add(token.toLowerCase(Locale.ROOT));
        }
        String normalized = shape.toString();
        if (offset != sql.length() || !normalized.startsWith("select ")) return new SqlShape("other", null);
        String fingerprint = UUID.nameUUIDFromBytes(normalized.getBytes(StandardCharsets.UTF_8)).toString();
        return new SqlShape(fingerprint, normalized.substring(0, Math.min(normalized.length(), 256)));
    }

    Map<String, Object> slowEvent(long ms, long threshold) {
        if (ms < threshold) return Map.of();
        var fields = new HashMap<String, Object>();
        fields.put("ms", ms);
        fields.put("fingerprint", fingerprint);
        if (template != null) fields.put("template", template);
        return fields;
    }
}
