package com.agentfoundry.skill;

import com.agentfoundry.assembly.SkillRequestReplay;
import com.agentfoundry.runtime.internal.SkillResultCosts;
import org.junit.jupiter.api.BeforeEach;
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

    private final Path source = Path.of(System.getProperty("logistics.v2")).toAbsolutePath();
    private SkillPackage v2;

    @BeforeEach
    void verifySource() throws Exception {
        v2 = SkillArchive.read(new MockMultipartFile("file", Files.readAllBytes(source)));
        assertThat(v2.name()).isEqualTo(ORIGINAL);
        assertThat(v2.resources()).extracting(SkillPackage.File::path).containsExactly(SOP);
        checkHash(v2.markdown().getBytes(UTF_8), "b6f919e56b730c66a46fd3fd0db48409012947ec1450e68748485352bd6ff8d2");
        checkHash(v2.resources().getFirst().content(), "c57ec4ceb34c30f4d1b71533e00ffba39668dd01ea2aa64ab80b9bb0e8fdd70c");
    }

    @Test
    void batchDetails() throws Exception {
        String anchor = "3. 按需查询物流：";
        assertThat(v2.markdown()).containsOnlyOnce(anchor);
        String a = v2.markdown().replace(anchor, anchor + BATCH.strip());
        var batch = archive(source.getParent(), "batcha", a, v2.resources());
        var costs = replay(batch, 1);
        assertThat(costs.resource()).isEqualTo(642);
        System.out.printf("A load=%d resource=%d%n", costs.load(), costs.resource());
    }

    @Test
    void compactInstructions() throws Exception {
        var templates = Path.of("src/test/resources/logistics");
        String b = v2.markdown().replace(SkillPackage.instructions(v2.markdown()),
                Files.readString(templates.resolve("instructions.md")).strip());
        assertThat(b).doesNotContain(BATCH.strip());
        var file = SkillPackage.File.of(SOP, Files.readAllBytes(templates.resolve("exception-sop.md")));
        var compact = archive(source.getParent(), "briefb", b, List.of(file));
        var before = replay(v2, 2);
        var after = replay(compact, 1);
        assertThat(before).isEqualTo(new SkillResultCosts(763, 642));
        assertThat(after.load()).isLessThan(before.load());
        assertThat(after.resource()).isLessThan(before.resource());

        // #98 had no compaction or retries. Hold all non-skill contributions fixed.
        int[] original = {1728, 2412, 2871, 3201, 3376, 3711, 3799, 4107, 4239};
        int total = 0;
        for (int i = 0; i < original.length; i++) {
            int estimate = original[i] - before.load() + after.load();
            if (i > 0) estimate += after.resource() - before.resource();
            total += estimate;
            System.out.printf("step=%d original=%d B=%d%n", i + 1, original[i], estimate);
        }
        System.out.printf("B load=%d resource=%d estimatedTotal=%d%n", after.load(), after.resource(), total);
    }

    private static SkillResultCosts replay(SkillPackage pack, int version) {
        var mapper = mock(SkillMapper.class);
        var bindings = mock(SkillBindings.class);
        var directory = new SkillDirectory(mapper, bindings);
        var summary = new SkillDirectory.Summary(2, pack.name(), pack.description(), true, version, 1);
        when(bindings.active(7, 2)).thenReturn(true);
        when(mapper.markdown(2, version, true)).thenReturn(pack.markdown());
        when(mapper.paths(2, version)).thenReturn(List.of(SOP));
        when(mapper.read(2, version, SOP)).thenReturn(pack.resources().getFirst());
        var results = SkillRequestReplay.capture(directory, summary, SOP);
        assertThat(results).noneMatch(message -> message.isToolError());
        assertThat(results.getFirst().content()).contains(SkillPackage.instructions(pack.markdown()));
        assertThat(results.getLast().content()).isEqualTo(SkillPackage.text(pack.resources().getFirst().content()));
        if (pack.name().equals("logistics-exception-briefb")) {
            assertThat(results.getLast().content())
                    .contains("metrics.stale_hours", "metrics.threshold_hours", "metrics.exceeded_hours",
                            "门禁 JSON 时将 metrics.exceeded_hours 原值映射到 over_threshold_hours，不重算",
                            "details.failure_event_code", "details.event_id",
                            "latest_event.event_code", "latest_event.event_id", "缺失或不符转人工，不补造")
                    .doesNotContain("metrics.over_threshold_hours");
        }
        when(mapper.read(2, version, SOP)).thenReturn(null);
        var missing = SkillRequestReplay.capture(directory, summary, SOP).getLast();
        assertThat(missing.isToolError()).isTrue();
        assertThat(missing.content()).contains("资源已不可用");
        when(mapper.read(2, version, SOP)).thenReturn(pack.resources().getFirst());
        when(bindings.active(7, 2)).thenReturn(false);
        assertThat(directory.read(7, summary, SOP)).isNull();
        assertThat(directory.load(7, summary)).isNull();
        return SkillResultCosts.from(results);
    }

    private static void checkHash(byte[] bytes, String expected) throws Exception {
        assertThat(HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes))).isEqualTo(expected);
    }

    private static SkillPackage archive(Path dir, String suffix, String markdown, List<SkillPackage.File> files) throws Exception {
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
        return SkillArchive.read(new MockMultipartFile("file", zip));
    }
}
