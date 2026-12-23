package com.agentfoundry.mcp;

public final class ToolResultTruncator {

    public static final int DEFAULT_MAX_CHARS = 8000;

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
        int cut = limit;
        if (cut > 0 && Character.isHighSurrogate(text.charAt(cut - 1))) {
            cut--;
        }
        return text.substring(0, cut)
                + "\n\n...[工具返回内容过长已截断：原始长度 " + text.length() + " 字符，仅展示前 " + cut + " 字符]";
    }
}
