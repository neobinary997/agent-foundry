package com.agentfoundry.skill;

import com.agentfoundry.common.exception.BizException;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.mock.web.MockMultipartFile;

import java.io.ByteArrayOutputStream;
import java.util.List;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class SkillArchiveTest {
    private static final String DOC = """
            ---
            name: weekly-report
            description: >
              生成周报
              和工作计划
            metadata:
              author: team
            allowed-tools: Bash
            ---
            阅读 references/说明.md
            """;

    @Test
    void preservesOriginalYamlAndBinaryWithoutRunningScripts() {
        var files = List.of(SkillPackage.File.of("references/说明.md", "示例".getBytes(UTF_8)),
                SkillPackage.File.of("assets/sample.bin", new byte[]{0, 1, -1}),
                SkillPackage.File.of("scripts/demo.sh", "exit 1".getBytes(UTF_8)));
        var result = read(SkillArchive.write("weekly-report", DOC, files));
        assertThat(result.description()).contains("生成周报 和工作计划");
        assertThat(result.markdown()).isEqualTo(DOC);
        assertThat(result.resources()).usingRecursiveComparison().isEqualTo(files);
        assertThat(result.resources().get(1).readable()).isFalse();
        assertThat(SkillPackage.instructions(result.markdown())).isEqualTo("阅读 references/说明.md");
    }

    @Test
    void acceptsFlatZipAndWindowsLineEndingsAndRejectsWrongRoot() throws Exception {
        var bytes = new ByteArrayOutputStream();
        try (var zip = new ZipOutputStream(bytes)) {
            zip.putNextEntry(new ZipEntry("SKILL.md"));
            zip.write(("\ufeff" + DOC.replace("\n", "\r\n")).getBytes(UTF_8));
        }
        assertThat(read(bytes.toByteArray()).name()).isEqualTo("weekly-report");
        assertThatThrownBy(() -> read(SkillArchive.write("wrong", DOC, List.of()))).isInstanceOf(BizException.class);
        assertThatThrownBy(() -> read(new byte[]{1, 2})).isInstanceOf(BizException.class);
    }

    @ParameterizedTest
    @ValueSource(strings = {"../outside", "/absolute", "d:\\bad", "a/../b", "a//b", "skill.MD", "SKILL.md/child", ".env", ".git/config", "secrets/id_rsa"})
    void rejectsUnsafeAndAmbiguousPaths(String path) {
        var bytes = SkillArchive.write("weekly-report", DOC, List.of(SkillPackage.File.of(path, new byte[1])));
        assertThatThrownBy(() -> read(bytes)).isInstanceOf(BizException.class);
    }

    @ParameterizedTest
    @ValueSource(strings = {"Bad", "a--b", "a-", "-a", "a b", "a\nname: other", "!!java.lang.String x"})
    void rejectsInvalidHeaders(String value) {
        assertThatThrownBy(() -> SkillPackage.parse(DOC.replace("weekly-report", value), List.of()))
                .isInstanceOf(BizException.class);
    }

    @Test
    void limitsInflatedSizeAndDescription() {
        var large = SkillPackage.File.of("file", new byte[SkillPackage.MAX_RESOURCE + 1]);
        assertThatThrownBy(() -> read(SkillArchive.write("weekly-report", DOC, List.of(large))))
                .isInstanceOf(BizException.class);
        assertThatThrownBy(() -> SkillPackage.parse(DOC.replace("生成周报", "a".repeat(1025)), List.of()))
                .isInstanceOf(BizException.class);
    }

    private SkillPackage read(byte[] bytes) {
        return SkillArchive.read(new MockMultipartFile("file", bytes));
    }
}
