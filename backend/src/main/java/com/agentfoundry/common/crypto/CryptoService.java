package com.agentfoundry.common.crypto;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.config.AgentFoundryProperties;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;

import javax.crypto.Cipher;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;
import java.util.Base64;

@Service
public class CryptoService {

    private static final String VERSION_PREFIX = "v1:";
    private static final String ALGORITHM = "AES/GCM/NoPadding";
    private static final int KEY_LENGTH_BYTES = 32;
    private static final int IV_LENGTH_BYTES = 12;
    private static final int TAG_LENGTH_BITS = 128;

    private final SecureRandom secureRandom = new SecureRandom();
    private final SecretKey secretKey;

    @Autowired
    public CryptoService(AgentFoundryProperties properties) {
        this(properties.getCrypto().getMasterKey());
    }

    public CryptoService(String rawMasterKey) {
        this.secretKey = parseKeyOrNull(rawMasterKey);
    }

    public String encrypt(String plaintext) {
        if (plaintext == null) {
            throw new BizException(ErrorCode.BAD_REQUEST, "待加密内容不能为空");
        }
        SecretKey key = requireKey();
        byte[] iv = new byte[IV_LENGTH_BYTES];
        secureRandom.nextBytes(iv);
        try {
            Cipher cipher = Cipher.getInstance(ALGORITHM);
            cipher.init(Cipher.ENCRYPT_MODE, key, new GCMParameterSpec(TAG_LENGTH_BITS, iv));
            byte[] cipherBytes = cipher.doFinal(plaintext.getBytes(StandardCharsets.UTF_8));
            byte[] combined = new byte[IV_LENGTH_BYTES + cipherBytes.length];
            System.arraycopy(iv, 0, combined, 0, IV_LENGTH_BYTES);
            System.arraycopy(cipherBytes, 0, combined, IV_LENGTH_BYTES, cipherBytes.length);
            return VERSION_PREFIX + Base64.getEncoder().encodeToString(combined);
        } catch (GeneralSecurityException ex) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "凭据加密失败", ex);
        }
    }

    public String decrypt(String encodedCiphertext) {
        if (encodedCiphertext == null || !encodedCiphertext.startsWith(VERSION_PREFIX)) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "凭据密文格式非法");
        }
        SecretKey key = requireKey();
        byte[] combined;
        try {
            combined = Base64.getDecoder().decode(encodedCiphertext.substring(VERSION_PREFIX.length()));
        } catch (IllegalArgumentException ex) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "凭据密文 Base64 解码失败", ex);
        }
        if (combined.length <= IV_LENGTH_BYTES + (TAG_LENGTH_BITS / 8)) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "凭据密文长度非法");
        }
        byte[] iv = new byte[IV_LENGTH_BYTES];
        byte[] cipherBytes = new byte[combined.length - IV_LENGTH_BYTES];
        System.arraycopy(combined, 0, iv, 0, IV_LENGTH_BYTES);
        System.arraycopy(combined, IV_LENGTH_BYTES, cipherBytes, 0, cipherBytes.length);
        try {
            Cipher cipher = Cipher.getInstance(ALGORITHM);
            cipher.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(TAG_LENGTH_BITS, iv));
            byte[] plainBytes = cipher.doFinal(cipherBytes);
            return new String(plainBytes, StandardCharsets.UTF_8);
        } catch (GeneralSecurityException ex) {
            throw new BizException(ErrorCode.CONFIGURATION_ERROR, "凭据解密失败，请检查 AGENTFOUNDRY_CRYPTO_KEY 是否匹配", ex);
        }
    }

    private SecretKey requireKey() {
        if (secretKey == null) {
            throw new BizException(
                    ErrorCode.CONFIGURATION_ERROR,
                    "未配置有效的 AGENTFOUNDRY_CRYPTO_KEY（需为 Base64 编码的 32 字节密钥）"
            );
        }
        return secretKey;
    }

    private static SecretKey parseKeyOrNull(String rawMasterKey) {
        if (rawMasterKey == null || rawMasterKey.isBlank()) {
            return null;
        }
        String trimmed = rawMasterKey.trim();
        try {
            byte[] decoded = Base64.getDecoder().decode(trimmed);
            if (decoded.length == KEY_LENGTH_BYTES) {
                return new SecretKeySpec(decoded, "AES");
            }
        } catch (IllegalArgumentException ignored) {
            // Fall through to raw 32-byte UTF-8 check
        }
        byte[] utf8 = trimmed.getBytes(StandardCharsets.UTF_8);
        if (utf8.length == KEY_LENGTH_BYTES) {
            return new SecretKeySpec(utf8, "AES");
        }
        return null;
    }
}
