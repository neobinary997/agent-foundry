package com.agentfoundry.auth;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.stereotype.Component;

import java.nio.CharBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.StandardCharsets;

@Component
public class PasswordCodec {

    private final BCryptPasswordEncoder encoder = new BCryptPasswordEncoder();
    private final int minLength;

    public PasswordCodec(@Value("${agentfoundry.auth.local-development:false}") boolean localDevelopment) {
        minLength = localDevelopment ? 5 : 15;
    }

    public String encode(String password) {
        if (!validEncoding(password) || password.codePointCount(0, password.length()) < minLength
                || password.codePoints().allMatch(c -> Character.isWhitespace(c) || Character.isSpaceChar(c))) {
            throw new IllegalArgumentException("密码须至少 " + minLength + " 个字符、包含非空白字符且不超过 72 个 UTF-8 字节");
        }
        return encoder.encode(password);
    }

    public boolean matches(String password, String hash) {
        return validEncoding(password) && hash != null && encoder.matches(password, hash);
    }

    private boolean validEncoding(String password) {
        if (password == null || password.isEmpty() || password.length() > 72) {
            return false;
        }
        try {
            return StandardCharsets.UTF_8.newEncoder().encode(CharBuffer.wrap(password)).remaining() <= 72;
        } catch (CharacterCodingException e) {
            return false;
        }
    }
}
