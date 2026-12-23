package com.agentfoundry.auth;

import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatIllegalArgumentException;

class PasswordCodecTest {

    private final PasswordCodec codec = new PasswordCodec(false);

    @Test
    void localDevelopmentAllowsFiveCharactersAndKeepsEncodingChecks() {
        var local = new PasswordCodec(true);
        String hash = local.encode("admin");
        assertThat(local.matches("admin", hash)).isTrue();
        assertThatIllegalArgumentException().isThrownBy(() -> codec.encode("admin"));
        assertThatIllegalArgumentException().isThrownBy(() -> local.encode("😀".repeat(4)));
        assertThatIllegalArgumentException().isThrownBy(() -> local.encode(" ".repeat(5)));
        assertThatIllegalArgumentException().isThrownBy(() -> local.encode("界".repeat(25)));
    }

    @Test
    void preservesWhitespaceAndVerifiesHash() {
        String password = "  example password  ";
        String hash = codec.encode(password);
        assertThat(hash).startsWith("$2");
        assertThat(codec.matches(password, hash)).isTrue();
        assertThat(codec.matches(password.strip(), hash)).isFalse();
    }

    @Test
    void validatesCodePointsAndUtf8Bytes() {
        assertThat(codec.encode("😀".repeat(15))).isNotBlank();
        String longest = "界".repeat(24);
        String hash = codec.encode(longest);
        assertThat(codec.matches(longest, hash)).isTrue();
        assertThat(codec.matches(longest + "a", hash)).isFalse();
        assertThatIllegalArgumentException().isThrownBy(() -> codec.encode("😀".repeat(14)));
        assertThatIllegalArgumentException().isThrownBy(() -> codec.encode("a".repeat(14)));
        assertThatIllegalArgumentException().isThrownBy(() -> codec.encode("a".repeat(73)));
        assertThatIllegalArgumentException().isThrownBy(() -> codec.encode("😀".repeat(19)));
        assertThatIllegalArgumentException().isThrownBy(() -> codec.encode(" ".repeat(15)));
        assertThatIllegalArgumentException().isThrownBy(() -> codec.encode("\u00a0".repeat(15)));
        assertThatIllegalArgumentException().isThrownBy(() -> codec.encode("a".repeat(15) + "\ud800"));
        assertThat(codec.matches("a".repeat(73), "unused")).isFalse();
        assertThat(codec.matches("a".repeat(15) + "\ud800", "unused")).isFalse();
    }

    @Test
    void normalizesUsernames() {
        assertThat(UsernamePolicy.normalize("  Admin.Test_1-  ")).isEqualTo("admin.test_1-");
        assertThatIllegalArgumentException().isThrownBy(() -> UsernamePolicy.normalize(" "));
        assertThatIllegalArgumentException().isThrownBy(() -> UsernamePolicy.normalize("用户"));
        assertThatIllegalArgumentException().isThrownBy(() -> UsernamePolicy.normalize("a".repeat(65)));
        assertThatIllegalArgumentException().isThrownBy(() -> UsernamePolicy.normalize("a b"));
    }
}
