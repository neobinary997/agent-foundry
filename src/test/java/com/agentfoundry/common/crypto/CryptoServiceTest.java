package com.agentfoundry.common.crypto;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import org.junit.jupiter.api.Test;

import java.security.SecureRandom;
import java.util.Base64;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class CryptoServiceTest {

    private static String randomMasterKeyBase64() {
        byte[] key = new byte[32];
        new SecureRandom().nextBytes(key);
        return Base64.getEncoder().encodeToString(key);
    }

    @Test
    void encryptAndDecryptRoundTripWithRandomIv() {
        CryptoService crypto = new CryptoService(randomMasterKeyBase64());
        String plaintext = "sk-test-secret-key-中文-9876543210";

        String encrypted1 = crypto.encrypt(plaintext);
        String encrypted2 = crypto.encrypt(plaintext);

        assertThat(encrypted1).startsWith("v1:");
        assertThat(encrypted2).startsWith("v1:");
        assertThat(encrypted1).isNotEqualTo(encrypted2);
        assertThat(crypto.decrypt(encrypted1)).isEqualTo(plaintext);
        assertThat(crypto.decrypt(encrypted2)).isEqualTo(plaintext);
    }

    @Test
    void decryptFailsOnTamperedCiphertext() {
        CryptoService crypto = new CryptoService(randomMasterKeyBase64());
        String encrypted = crypto.encrypt("sk-original-secret");

        byte[] raw = Base64.getDecoder().decode(encrypted.substring(3));
        raw[raw.length - 1] ^= 0x01;
        String tampered = "v1:" + Base64.getEncoder().encodeToString(raw);

        assertThatThrownBy(() -> crypto.decrypt(tampered))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.CONFIGURATION_ERROR);
    }

    @Test
    void decryptFailsWithDifferentMasterKey() {
        CryptoService cryptoA = new CryptoService(randomMasterKeyBase64());
        CryptoService cryptoB = new CryptoService(randomMasterKeyBase64());

        String encrypted = cryptoA.encrypt("sk-secret-value");
        assertThatThrownBy(() -> cryptoB.decrypt(encrypted))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.CONFIGURATION_ERROR);
    }

    @Test
    void missingOrInvalidMasterKeyThrowsConfigurationError() {
        CryptoService missing = new CryptoService("");
        assertThatThrownBy(() -> missing.encrypt("secret"))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.CONFIGURATION_ERROR);

        CryptoService shortKey = new CryptoService("too-short");
        assertThatThrownBy(() -> shortKey.encrypt("secret"))
                .isInstanceOf(BizException.class)
                .extracting(ex -> ((BizException) ex).errorCode())
                .isEqualTo(ErrorCode.CONFIGURATION_ERROR);
    }

    @Test
    void maskApiKeyNeverExposesFullSecret() {
        assertThat(MaskingUtils.maskApiKey(null)).isEmpty();
        assertThat(MaskingUtils.maskApiKey("   ")).isEmpty();
        assertThat(MaskingUtils.maskApiKey("abcd")).isEqualTo("****");
        assertThat(MaskingUtils.maskApiKey("12345678")).isEqualTo("12****");
        assertThat(MaskingUtils.maskApiKey("sk-proj-abcdef1234")).isEqualTo("sk-****1234");
        assertThat(MaskingUtils.maskApiKey("ant_key_99887766")).isEqualTo("ant****7766");
    }
}
