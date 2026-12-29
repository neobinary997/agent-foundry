package com.agentfoundry.knowledge;

import com.agentfoundry.knowledge.document.ChunkingConfig;
import com.agentfoundry.knowledge.document.DocumentChunker;
import com.agentfoundry.knowledge.document.OfficeDocumentParser;
import com.agentfoundry.knowledge.document.UploadDocumentSource;
import com.agentfoundry.knowledge.storage.FileStorage;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.llm.LlmModelDirectory;
import com.agentfoundry.llm.ModelSummary;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockMultipartFile;
import tools.jackson.databind.ObjectMapper;

import java.util.Map;
import java.util.Optional;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.*;

class ChunkPreviewServiceTest {
    private static final String CONFIG = """
            {"chunkStrategy":"MARKDOWN","chunkSize":150,"chunkOverlap":10,"embeddingModelId":9,
             "chunkConfig":{"headingLevel":2}}
            """;
    private static final String BODY = "# 章节\n😀\n## 小节\n" + "甲".repeat(210);
    private final KnowledgeMapper bases = mock(KnowledgeMapper.class);
    private final LlmModelDirectory models = mock(LlmModelDirectory.class);
    private final FileStorage files = mock(FileStorage.class);
    private final KnowledgeBase base = mock(KnowledgeBase.class);
    private final ChunkPreviewService preview = new ChunkPreviewService(bases, models,
            new UploadDocumentSource(files, new OfficeDocumentParser()), new DocumentChunker(), new ObjectMapper());

    ChunkPreviewServiceTest() {
        when(bases.base(5L, false)).thenReturn(base);
        when(base.id()).thenReturn(5L);
        when(base.embeddingModelId()).thenReturn(9L);
        when(base.chunkingConfig()).thenReturn(new ChunkingConfig("MARKDOWN", 150, 10, Map.of("headingLevel", 2)));
        var model = new ModelSummary(9L, 1L, "p", "OPENAI", true, "embed", "Embed", "EMBEDDING",
                110, null, 2, 110, false, false, true);
        when(models.findModel(9L)).thenReturn(Optional.of(model));
    }

    @Test
    void filePreviewDoesNotStoreContentAndStatsCoverAllPages() {
        var first = preview.preview(5, null, file(BODY), CONFIG, 1, 1);
        var second = preview.preview(5, null, file(BODY), CONFIG, 2, 1);
        var all = preview.preview(5, null, file(BODY), CONFIG, 1, 100);
        assertThat(first.items()).hasSize(1);
        assertThat(first.items().getFirst().charCount()).isEqualTo(6);
        assertThat(first.total()).isGreaterThan(1).isEqualTo(all.items().size());
        assertThat(second.items().getFirst()).isEqualTo(all.items().get(1));
        assertThat(second.items().getFirst().location()).contains("章节", "小节");
        assertThat(first.distribution()).isEqualTo(second.distribution());
        assertThat(first.distribution().stream().mapToInt(ChunkPreview.Bucket::count).sum()).isEqualTo(first.total());
        var stats = all.items().stream().mapToInt(ChunkPreview.Item::charCount).summaryStatistics();
        assertThat(first.minLength()).isEqualTo(stats.getMin());
        assertThat(first.maxLength()).isEqualTo(stats.getMax()).isLessThanOrEqualTo(110);
        assertThat(first.averageLength()).isEqualTo(stats.getAverage());
        assertThat(first.effectiveSize()).isEqualTo(110);
        assertThat(first.previewToken()).isNotBlank().isEqualTo(second.previewToken());
        verifyNoInteractions(files);
        verify(bases, times(3)).base(5L, false);
        verify(models, times(3)).findModel(9L);
        verifyNoMoreInteractions(bases, models);
    }

    @Test
    void existingDocumentIsScopedAndPreviewMatchesUpload() {
        assertThatThrownBy(() -> preview.preview(5, 7L, null, CONFIG, 1, 5))
                .isInstanceOfSatisfying(BizException.class, e -> assertThat(e.errorCode()).isEqualTo(ErrorCode.NOT_FOUND));
        verifyNoInteractions(files);
        when(bases.previewSource(5L, 7L)).thenReturn(new KnowledgeIndexMapper.Source(7, "s", "1", null, "key", "demo.md"));
        when(files.read("key")).thenReturn(BODY.getBytes(UTF_8));
        var existing = preview.preview(5, 7L, null, CONFIG, 1, 5);
        assertThat(existing.previewToken()).isNull();
        assertThat(existing.items()).isEqualTo(preview.preview(5, null, file(BODY), CONFIG, 1, 5).items());
        verify(files).read("key");
        verifyNoMoreInteractions(files);
    }

    @Test
    void cachedPagesRequireSameIdentityConfigurationAndSource() {
        var first = preview.preview(11L, 5, null, file(BODY), null, CONFIG, 1, 1);
        var second = preview.preview(11L, 5, null, null, first.previewId(), CONFIG, 2, 1);
        assertThat(second.items().getFirst().chunkIndex()).isEqualTo(1);
        assertThat(second.distribution()).isEqualTo(first.distribution());
        assertThat(second.previewToken()).isEqualTo(first.previewToken());
        assertThatThrownBy(() -> preview.preview(12L, 5, null, null, first.previewId(), CONFIG, 2, 1))
                .isInstanceOf(BizException.class);
        assertThatThrownBy(() -> preview.preview(11L, 5, null, null, first.previewId(),
                CONFIG.replace(":150", ":151"), 2, 1)).isInstanceOf(BizException.class);
        assertThatThrownBy(() -> preview.preview(11L, 5, null, file("另一份文件"), first.previewId(), CONFIG, 2, 1))
                .isInstanceOf(BizException.class);
        var source = new KnowledgeIndexMapper.Source(7, "s", "1", null, "key", "demo.md");
        when(bases.previewSource(5L, 7L)).thenReturn(source);
        when(files.read("key")).thenReturn(BODY.getBytes(UTF_8));
        var existing = preview.preview(11L, 5, 7L, null, null, CONFIG, 1, 1);
        preview.preview(11L, 5, 7L, null, existing.previewId(), CONFIG, 2, 1);
        verify(files, times(1)).read("key");
        when(bases.previewSource(5L, 7L)).thenReturn(new KnowledgeIndexMapper.Source(7, "s", "2", null, "key", "demo.md"));
        assertThatThrownBy(() -> preview.preview(11L, 5, 7L, null, existing.previewId(), CONFIG, 2, 1))
                .isInstanceOf(BizException.class);
        preview.preview(11L, 5, null, file(BODY), null, CONFIG, 1, 1);
        assertThatThrownBy(() -> preview.preview(11L, 5, null, null, first.previewId(), CONFIG, 2, 1))
                .isInstanceOf(BizException.class);
    }

    @Test
    void detectsFileModelAndConfigurationChangesAtConfirmation() {
        var result = preview.preview(5, null, file(BODY), CONFIG, 1, 5);
        var check = preview.verifyUpload(file(BODY), result.previewToken());
        check.accept(base, 110);
        assertThatThrownBy(() -> preview.verifyUpload(file("不同正文"), result.previewToken()).accept(base, 110))
                .isInstanceOfSatisfying(BizException.class, e -> assertThat(e.errorCode()).isEqualTo(ErrorCode.CONFLICT));
        assertThatThrownBy(() -> check.accept(base, 100)).isInstanceOf(BizException.class);
        when(base.chunkingConfig()).thenReturn(new ChunkingConfig("MARKDOWN", 150, 10, Map.of("headingLevel", 4)));
        assertThatThrownBy(() -> check.accept(base, 110)).isInstanceOf(BizException.class);
        verifyNoInteractions(files);
    }

    @Test
    void rejectsAmbiguousSourceInvalidFilesOrSettingsWithoutPersistence() {
        assertThatThrownBy(() -> preview.preview(5, 7L, file(BODY), CONFIG, 1, 5)).isInstanceOf(BizException.class);
        assertThatThrownBy(() -> preview.preview(5, null, null, CONFIG, 1, 5)).isInstanceOf(BizException.class);
        assertThatThrownBy(() -> preview.preview(5, null, file(""), CONFIG, 1, 5)).isInstanceOf(BizException.class);
        assertThatThrownBy(() -> preview.preview(5, null, file(BODY), CONFIG, 1, 101)).isInstanceOf(BizException.class);
        for (String invalid : new String[]{"{", "null", CONFIG.replace("MARKDOWN", "OTHER"),
                CONFIG.replace("headingLevel", "unknown"), CONFIG.replace(":10,", ":110,")}) {
            assertThatThrownBy(() -> preview.preview(5, null, file(BODY), invalid, 1, 5))
                    .isInstanceOfSatisfying(BizException.class, e -> assertThat(e.errorCode()).isEqualTo(ErrorCode.BAD_REQUEST));
        }
        verifyNoInteractions(files);
    }

    private static MockMultipartFile file(String text) {
        return new MockMultipartFile("file", "demo.md", "text/markdown", text.getBytes(UTF_8));
    }
}
