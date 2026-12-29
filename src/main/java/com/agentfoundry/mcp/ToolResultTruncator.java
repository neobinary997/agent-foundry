package com.agentfoundry.mcp;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.node.ArrayNode;
import tools.jackson.databind.node.ObjectNode;

import java.util.Map;

/**
 * Structure-aware truncator for tool results:
 * - Preserves valid JSON for large arrays or objects with a dominant array field, attaching item count metadata.
 * - Uses head + tail truncation for long plain text/logs so both context and trailing conclusions survive.
 * - Always protects UTF-16 surrogate pairs when slicing strings.
 */
public final class ToolResultTruncator {

    public static final int DEFAULT_MAX_CHARS = 8000;
    private static final int SMART_TRUNCATE_MIN_LIMIT = 200;
    private static final ObjectMapper JSON = new ObjectMapper();

    private ToolResultTruncator() {
    }

    public static String truncate(String text, int maxChars) {
        if (text == null) {
            return "";
        }
        int limit = maxChars > 0 ? maxChars : DEFAULT_MAX_CHARS;
        if (text.length() <= limit) {
            return text;
        }
        if (limit < SMART_TRUNCATE_MIN_LIMIT) {
            return truncateHeadOnly(text, limit);
        }

        String jsonShaped = tryTruncateJson(text, limit);
        if (jsonShaped != null) {
            return jsonShaped;
        }
        return truncateHeadAndTail(text, limit);
    }

    private static String tryTruncateJson(String text, int limit) {
        String trimmed = text.trim();
        if (trimmed.isEmpty() || (trimmed.charAt(0) != '[' && trimmed.charAt(0) != '{')) {
            return null;
        }
        JsonNode root;
        try {
            root = JSON.readTree(trimmed);
        } catch (RuntimeException ex) {
            return null;
        }
        if (root == null) {
            return null;
        }
        if (root.isArray()) {
            return truncateTopLevelArray((ArrayNode) root, text.length(), limit);
        }
        if (root.isObject()) {
            return truncateObjectWithDominantArray((ObjectNode) root, text.length(), limit);
        }
        return null;
    }

    private static String truncateTopLevelArray(ArrayNode array, int originalChars, int limit) {
        int totalItems = array.size();
        if (totalItems == 0) {
            return null;
        }
        ObjectNode wrapper = JSON.createObjectNode();
        ArrayNode kept = wrapper.putArray("items");
        wrapper.put("_truncated", true);
        wrapper.put("_totalItems", totalItems);
        wrapper.put("_shownItems", 0);
        wrapper.put("_originalChars", originalChars);

        int shown = 0;
        for (int i = 0; i < totalItems; i++) {
            kept.add(array.get(i));
            wrapper.put("_shownItems", i + 1);
            String candidate = JSON.writeValueAsString(wrapper);
            if (candidate.length() > limit) {
                kept.remove(kept.size() - 1);
                break;
            }
            shown = i + 1;
        }
        if (shown == 0) {
            return null;
        }
        wrapper.put("_shownItems", shown);
        return JSON.writeValueAsString(wrapper);
    }

    private static String truncateObjectWithDominantArray(ObjectNode object, int originalChars, int limit) {
        String dominantKey = null;
        ArrayNode dominantArray = null;
        int dominantSerializedLen = 0;

        for (Map.Entry<String, JsonNode> entry : object.properties()) {
            if (entry.getValue() instanceof ArrayNode arr && !arr.isEmpty()) {
                int len = JSON.writeValueAsString(arr).length();
                if (len > dominantSerializedLen) {
                    dominantSerializedLen = len;
                    dominantKey = entry.getKey();
                    dominantArray = arr;
                }
            }
        }
        if (dominantKey == null || dominantArray == null || dominantSerializedLen * 2 < originalChars) {
            return null;
        }

        ObjectNode copy = JSON.createObjectNode();
        for (Map.Entry<String, JsonNode> entry : object.properties()) {
            if (!entry.getKey().equals(dominantKey)) {
                copy.set(entry.getKey(), entry.getValue());
            }
        }
        ArrayNode kept = copy.putArray(dominantKey);
        copy.put("_truncated", true);
        copy.put("_truncatedField", dominantKey);
        copy.put("_totalItems", dominantArray.size());
        copy.put("_shownItems", 0);
        copy.put("_originalChars", originalChars);

        int shown = 0;
        for (int i = 0; i < dominantArray.size(); i++) {
            kept.add(dominantArray.get(i));
            copy.put("_shownItems", i + 1);
            String candidate = JSON.writeValueAsString(copy);
            if (candidate.length() > limit) {
                kept.remove(kept.size() - 1);
                break;
            }
            shown = i + 1;
        }
        if (shown == 0) {
            return null;
        }
        copy.put("_shownItems", shown);
        return JSON.writeValueAsString(copy);
    }

    private static String truncateHeadAndTail(String text, int limit) {
        // Include the omission notice in the budget so downstream caps never discard the tail.
        String prefix = "\n\n...[工具返回内容过长已截断：原始长度 " + text.length() + " 字符，省略中间 ";
        String suffix = " 字符，保留首尾内容]...\n\n";
        int available = limit - prefix.length() - suffix.length() - Integer.toString(text.length()).length();
        int headCut = Math.max(1, (int) (available * 0.65));
        if (headCut < text.length() && Character.isHighSurrogate(text.charAt(headCut - 1))) {
            headCut--;
        }
        int tailChars = Math.max(1, available - headCut);
        int tailStart = Math.max(headCut, text.length() - tailChars);
        if (tailStart < text.length() && Character.isLowSurrogate(text.charAt(tailStart))) {
            tailStart++;
        }
        if (tailStart <= headCut) {
            return truncateHeadOnly(text, limit);
        }
        int omitted = tailStart - headCut;
        return text.substring(0, headCut) + prefix + omitted + suffix + text.substring(tailStart);
    }

    private static String truncateHeadOnly(String text, int limit) {
        int cut = limit;
        if (cut > 0 && Character.isHighSurrogate(text.charAt(cut - 1))) {
            cut--;
        }
        return text.substring(0, cut)
                + "\n\n...[工具返回内容过长已截断：原始长度 " + text.length() + " 字符，仅展示前 " + cut + " 字符]";
    }
}
