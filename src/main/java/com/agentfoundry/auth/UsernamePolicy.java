package com.agentfoundry.auth;

import java.util.Locale;
import java.util.regex.Pattern;

public final class UsernamePolicy {

    private static final Pattern USERNAME = Pattern.compile("[A-Za-z0-9._-]{1,64}");

    private UsernamePolicy() {
    }

    public static String normalize(String username) {
        String trimmed = username == null ? "" : username.strip();
        if (!USERNAME.matcher(trimmed).matches()) {
            throw new IllegalArgumentException("账号格式无效");
        }
        return trimmed.toLowerCase(Locale.ROOT);
    }
}
