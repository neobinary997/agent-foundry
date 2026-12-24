package com.agentfoundry.knowledge.document;

import com.agentfoundry.common.exception.BizException;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class ChunkingStrategyTest {
    private final DocumentChunker chunker = new DocumentChunker();

    @Test
    void normalizesDefaultsAndRejectsIncompatibleOptions() {
        assertThat(new ChunkingConfig(null, 100, 5, null)).isEqualTo(
                new ChunkingConfig("RECURSIVE", 100, 5, Map.of("separatorPreset", "DEFAULT")));
        assertThat(new ChunkingConfig("markdown", 100, 5, null)).isEqualTo(
                new ChunkingConfig("MARKDOWN", 100, 5, Map.of("headingLevel", 6)));
        assertThatThrownBy(() -> new ChunkingConfig("missing", 100, 5, null)).isInstanceOf(BizException.class);
        assertThatThrownBy(() -> new ChunkingConfig("FIXED", 100, 5, Map.of("headingLevel", 3)))
                .isInstanceOf(BizException.class);
        assertThatThrownBy(() -> new ChunkingConfig("RECURSIVE", 100, 5, Map.of("separatorPreset", "CUSTOM")))
                .isInstanceOf(BizException.class);
        for (Object invalid : List.of(0, 7, "1", 1.5, true)) {
            assertThatThrownBy(() -> new ChunkingConfig("MARKDOWN", 100, 5, Map.of("headingLevel", invalid)))
                    .isInstanceOf(BizException.class);
        }
        assertThatThrownBy(() -> new ChunkingConfig("FIXED", 100, 50, null).effectiveSize(50))
                .isInstanceOf(BizException.class);
    }

    @Test
    void fixedKeepsLegacyLineBreakSearchParagraphLocationAndOverlap() {
        var doc = doc("a.txt", "甲乙丙丁\n戊己庚辛壬癸子");
        assertThat(split(doc, "FIXED", 8, 2)).containsExactly(
                new DocumentChunk("甲乙丙丁", "第 1 段"),
                new DocumentChunk("丁\n戊己庚辛壬癸", "第 1 段"),
                new DocumentChunk("壬癸子", "第 2 段"));
        assertThat(split(doc("a.md", "甲\n乙丙丁戊己庚辛壬"), "FIXED", 8, 0)).containsExactly(
                new DocumentChunk("甲\n乙丙丁戊己庚", "第 1 段"), new DocumentChunk("辛壬", "第 2 段"));
    }

    @ParameterizedTest
    @ValueSource(strings = {"FIXED", "RECURSIVE", "MARKDOWN"})
    void sectionsAndPagesAreIndependentAndTheModelLimitsChunkSize(String strategy) {
        var doc = new Document("sample.pdf", "memory", "id", "v1", null, null,
                List.of(new Document.Section("甲乙😀丙丁", "第 1 页"),
                        new Document.Section("戊己", "第 2 页")), Map.of());
        var config = new ChunkingConfig(strategy, 100, 1, Map.of());
        assertThat(chunker.split(doc, config, 3)).containsExactly(
                new DocumentChunk("甲乙😀", "第 1 页"), new DocumentChunk("😀丙丁", "第 1 页"),
                new DocumentChunk("戊己", "第 2 页"));
        assertThatThrownBy(() -> split(doc("a.txt", " \n "), strategy, 10, 0)).isInstanceOf(BizException.class);
        assertThatThrownBy(() -> split(doc("a.txt", "a".repeat(10002)), strategy, 2, 1))
                .isInstanceOf(BizException.class).hasMessageContaining("分片过多");
    }

    @Test
    void recursiveKeepsPunctuationAndCombinesWholeSmallSentences() {
        var doc = doc("a.txt", "甲乙。丙？丁戊！A,B.C");
        assertThat(split(doc, "RECURSIVE", 6, 0)).extracting(DocumentChunk::content)
                .containsExactly("甲乙。丙？", "丁戊！", "A,B.C");
        var preset = new ChunkingConfig("RECURSIVE", 6, 0, Map.of("separatorPreset", "PARAGRAPH"));
        assertThat(chunker.split(doc, preset, 100)).extracting(DocumentChunk::content)
                .containsExactly("甲乙。丙？丁", "戊！A,B.", "C");
        assertThat(split(doc("a.txt", "甲乙，丙丁戊己庚"), "RECURSIVE", 5, 0)).extracting(DocumentChunk::content)
                .containsExactly("甲乙，", "丙丁戊己庚");
    }

    @Test
    void recursivePrefersParagraphAndNewlineBeforeSmallerBoundaries() {
        String text = "标题。\n\n甲。乙丙。\n丁戊己。";
        assertThat(split(doc("a.docx", text), "RECURSIVE", 8, 0)).containsExactly(
                new DocumentChunk("标题。", "第 1 段"), new DocumentChunk("甲。乙丙。", "第 3 段"),
                new DocumentChunk("丁戊己。", "第 4 段"));
        assertThat(split(doc("a.txt", "甲乙丙丁。戊己庚辛。"), "RECURSIVE", 6, 3)).extracting(DocumentChunk::content)
                .containsExactly("甲乙丙丁。", "。戊己庚辛。");
    }

    @Test
    void recursivePreservesNonWhitespaceContentAcrossWindowSizes() {
        String text = "说明\n \n标题！语义，二、三。hello world, abc.\n" + "过长的输入😀".repeat(23) + "。结尾";
        for (int size = 1; size <= 30; size++) {
            var chunks = split(doc("a.txt", text), "RECURSIVE", size, 0);
            var joined = new StringBuilder();
            for (DocumentChunk chunk : chunks) {
                String content = chunk.content();
                assertThat(content.codePointCount(0, content.length())).isLessThanOrEqualTo(size);
                joined.append(content);
            }
            assertThat(joined.toString().replaceAll("\\s", "")).isEqualTo(text.replaceAll("\\s", ""));
        }
        assertThat(split(doc("a.md", "头" + " ".repeat(20000) + "尾"), "RECURSIVE", 100, 99))
                .extracting(DocumentChunk::content).containsExactly("头", "尾");
    }

    @Test
    void markdownPreservesPreambleResetsHeadingPathsAndNeverOverlapsSections() {
        var doc = doc("manual.MD", "说明\n# 甲\n内容\n### 细节\n解释\n## 乙\n示例\n# 丙\n结尾");
        assertThat(split(doc, "MARKDOWN", 100, 20)).containsExactly(
                new DocumentChunk("说明", "第 1 段"),
                new DocumentChunk("# 甲\n内容", "第 2 段 · 甲"),
                new DocumentChunk("### 细节\n解释", "第 4 段 · 甲 > 细节"),
                new DocumentChunk("## 乙\n示例", "第 6 段 · 甲 > 乙"),
                new DocumentChunk("# 丙\n结尾", "第 8 段 · 丙"));
        var level = new ChunkingConfig("MARKDOWN", 100, 20, Map.of("headingLevel", 1));
        assertThat(chunker.split(doc, level, 100)).extracting(DocumentChunk::content)
                .containsExactly("说明", "# 甲\n内容\n### 细节\n解释\n## 乙\n示例", "# 丙\n结尾");
    }

    @Test
    void markdownIgnoresFencedCodeAndIndentedOrMalformedHeadings() {
        String section = "# 根\n````md\n# 代码\n```\n## 仍是代码\n````\n~~~\n# 代码\n~~~\n    # 缩进\n#无空格";
        assertThat(split(doc("a.md", section + "\n## 子标题"), "MARKDOWN", 100, 10))
                .extracting(DocumentChunk::content).containsExactly(section, "## 子标题");
    }

    @Test
    void markdownUsesRecursiveFallbackAndKeepsChapterPathOnLongContent() {
        String body = "甲😀乙。丙丁戊，己庚辛壬癸。";
        for (Document d : List.of(doc("a.md", body), doc("a.txt", "# 标题\n" + body))) {
            assertThat(split(d, "MARKDOWN", 6, 2)).isEqualTo(split(d, "RECURSIVE", 6, 2));
        }
        var marked = new Document("title", "memory", "id", "v1", null, null,
                List.of(new Document.Section("# 甲\n" + body, "文档页")), Map.of("format", "md"));
        assertThat(split(marked, "MARKDOWN", 6, 2)).hasSizeGreaterThan(1).allSatisfy(c -> {
            assertThat(c.location()).isEqualTo("文档页 · 甲");
            assertThat(c.content().codePointCount(0, c.content().length())).isLessThanOrEqualTo(6);
        });
    }

    private Document doc(String name, String text) {
        return new Document(name, "memory", "id", "v1", null, null,
                List.of(new Document.Section(text, null)), Map.of());
    }

    private List<DocumentChunk> split(Document doc, String strategy, int size, int overlap) {
        return chunker.split(doc, new ChunkingConfig(strategy, size, overlap, null), 100);
    }
}
