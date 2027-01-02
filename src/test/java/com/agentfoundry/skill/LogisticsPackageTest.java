package com.agentfoundry.skill;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.List;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.multipart;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

/** Offline experiment only. Never connect the import endpoint to a live database. */
@EnabledIfSystemProperty(named = "logistics.v2", matches = ".+")
class LogisticsPackageTest {
    private static final String ORIGINAL = "logistics-exception-triage";
    private static final String SOP = "references/exception-sop.md";
    private static final String BATCH = """
            取得同一快照的异常 ID 后，在同一轮一次发出相互独立的只读详情调用，每批最多 4 个。只用已返回的参数，不猜测；分页和有依赖的调用按序执行，客服历史按证据需要再查。
            """;

    @Test
    void buildFromVerifiedExportAndImport() throws Exception {
        var source = Path.of(System.getProperty("logistics.v2")).toAbsolutePath();
        var v2 = SkillArchive.read(new MockMultipartFile("file", Files.readAllBytes(source)));
        assertThat(v2.name()).isEqualTo(ORIGINAL);
        assertThat(v2.resources()).extracting(SkillPackage.File::path).containsExactly(SOP);
        checkHash(v2.markdown().getBytes(UTF_8), "b6f919e56b730c66a46fd3fd0db48409012947ec1450e68748485352bd6ff8d2");
        checkHash(v2.resources().getFirst().content(), "c57ec4ceb34c30f4d1b71533e00ffba39668dd01ea2aa64ab80b9bb0e8fdd70c");

        String anchor = "3. 按需查询物流：";
        assertThat(v2.markdown()).containsOnlyOnce(anchor);
        String a = v2.markdown().replace(anchor, anchor + BATCH.strip());
        archive(source.getParent(), "batcha", a, v2.resources());
    }

    private static void checkHash(byte[] bytes, String expected) throws Exception {
        assertThat(HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes))).isEqualTo(expected);
    }

    private static void archive(Path dir, String suffix, String markdown, List<SkillPackage.File> files) throws Exception {
        String name = "logistics-exception-" + suffix;
        String doc = markdown.replace("name: " + ORIGINAL, "name: " + name);
        byte[] zip = SkillArchive.write(name, doc, files);
        var mapper = mock(SkillMapper.class);
        when(mapper.create(eq(name), anyString(), eq(false), eq(1))).thenReturn(7L);
        when(mapper.find(7, false)).thenReturn(new SkillDirectory.Summary(7, name, "test", false, 1, 1));
        var service = new SkillAdminService(mapper, mock(SkillBindings.class));
        MockMvcBuilders.standaloneSetup(new SkillAdminController(service)).build()
                .perform(multipart("/api/admin/skills/import").file("file", zip))
                .andExpect(status().isOk());
        verify(mapper).addVersion(7, 1, doc);
        verify(mapper).addFiles(eq(7L), eq(1), argThat(actual -> actual.size() == 1
                && actual.getFirst().path().equals(SOP) && actual.getFirst().readable()
                && java.util.Arrays.equals(actual.getFirst().content(), files.getFirst().content())));
        Files.write(dir.resolve(name + ".zip"), zip);
    }
}
