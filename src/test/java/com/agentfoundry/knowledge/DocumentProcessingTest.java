package com.agentfoundry.knowledge;

import com.agentfoundry.knowledge.document.ChunkingConfig;
import com.agentfoundry.knowledge.document.Document;
import com.agentfoundry.knowledge.document.DocumentChunk;
import com.agentfoundry.knowledge.document.DocumentChunker;
import com.agentfoundry.knowledge.document.DocumentSource;
import com.agentfoundry.knowledge.document.OfficeDocumentParser;
import com.agentfoundry.knowledge.document.UploadDocumentSource;
import com.agentfoundry.knowledge.storage.LocalFileStorage;

import com.agentfoundry.common.exception.BizException;
import org.apache.pdfbox.pdmodel.PDDocument;
import org.apache.pdfbox.pdmodel.PDPage;
import org.apache.pdfbox.pdmodel.PDPageContentStream;
import org.apache.pdfbox.pdmodel.font.PDType1Font;
import org.apache.pdfbox.pdmodel.font.Standard14Fonts;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.mock.web.MockMultipartFile;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.assertj.core.api.Assertions.*;

class DocumentProcessingTest {
    private final OfficeDocumentParser parser = new OfficeDocumentParser();
    private final DocumentChunker chunker = new DocumentChunker();

    @Test
    void chunkingNeedsNoFileAndDoesNotSplitSurrogatePairs() {
        var doc = new Document("title", "memory", "id", "v1", null, null,
                List.of(new Document.Section("甲乙😀丙丁", "位置")), Map.of());
        assertThat(chunker.split(doc, 3, 1)).containsExactly(
                new DocumentChunk("甲乙😀", "位置"), new DocumentChunk("😀丙丁", "位置"));
        assertThatThrownBy(() -> chunker.split(doc, 3, 3)).isInstanceOf(BizException.class);
    }

    @Test
    void sameNameSurvivesRestartAndCannotEscapeStorage(@TempDir Path root) throws IOException {
        var first = new LocalFileStorage(root);
        String one = first.save(upload("demo.MD", "# 标题\r\n内容"));
        String two = first.save(upload("demo.MD", "另一份"));
        assertThat(two).isNotEqualTo(one);
        var second = new LocalFileStorage(root);
        var source = new UploadDocumentSource(second, parser);
        var doc = source.load(new DocumentSource.Input("source", "v1", null, one, "demo.MD"));
        assertThat(doc.sourceId()).isEqualTo("source");
        assertThat(doc.sections().getFirst().text()).isEqualTo("# 标题\n内容");
        assertThat(fixed(doc.sections())).containsExactly(new DocumentChunk("# 标题\n内容", "第 1 段"));
        second.delete(one);
        second.delete(one);
        assertThatThrownBy(() -> second.read(one)).isInstanceOf(BizException.class);
        assertThat(second.read(two)).isEqualTo("另一份".getBytes(UTF_8));
        assertThatThrownBy(() -> second.delete("../" + two)).isInstanceOf(BizException.class);
        assertThatThrownBy(() -> second.save(upload("../outside.md", "x"))).isInstanceOf(BizException.class);
        assertThatThrownBy(() -> second.save(upload("test.txt", ""))).isInstanceOf(BizException.class);
        assertThatThrownBy(() -> second.save(upload("bad.exe", "x"))).isInstanceOf(BizException.class);
        Files.createSymbolicLink(root.resolve(one), root.resolve(two));
        assertThatThrownBy(() -> second.read(one)).isInstanceOf(BizException.class);
    }

    @Test
    void parseTextAndRejectInvalidInputs() {
        var sections = parser.parse("a.txt", "\uFEFF演示".getBytes(UTF_8));
        assertThat(sections.getFirst().text()).isEqualTo("演示");
        assertThat(fixed(sections)).containsExactly(new DocumentChunk("演示", "第 1 段"));
        assertThatThrownBy(() -> parser.parse("a.txt", new byte[]{-1})).isInstanceOf(BizException.class);
        assertThatThrownBy(() -> parser.parse("a.pdf", new byte[0])).isInstanceOf(BizException.class);
        assertThatThrownBy(() -> parser.parse("a.md", "  ".getBytes(UTF_8))).isInstanceOf(BizException.class);
    }

    @Test
    void extractDocxTextWithoutExternalEntities() throws IOException {
        String body = "<w:document xmlns:w='urn:test'><w:p><w:r><w:t>说明</w:t></w:r></w:p></w:document>";
        var sections = parser.parse("a.docx", zip(body));
        assertThat(sections.getFirst().text()).isEqualTo("说明\n");
        assertThat(fixed(sections)).containsExactly(new DocumentChunk("说明", "第 1 段"));
        byte[] unsafe = zip("<!DOCTYPE document [<!ENTITY secret SYSTEM 'file:///missing'>]>"
                + body.replace("说明", "&secret;"));
        assertThatThrownBy(() -> parser.parse("a.docx", unsafe)).isInstanceOf(BizException.class);
    }

    @Test
    void pdfTextPreservesPages() throws IOException {
        var output = new ByteArrayOutputStream();
        try (var pdf = new PDDocument()) {
            for (int i = 1; i <= 2; i++) {
                var page = new PDPage();
                pdf.addPage(page);
                try (var stream = new PDPageContentStream(pdf, page)) {
                    stream.beginText();
                    stream.setFont(new PDType1Font(Standard14Fonts.FontName.HELVETICA), 12);
                    stream.newLineAtOffset(40, 500);
                    stream.showText("Page " + i);
                    stream.endText();
                }
            }
            pdf.save(output);
        }
        var pages = parser.parse("a.pdf", output.toByteArray());
        assertThat(pages).containsExactly(
                new Document.Section("Page 1", "第 1 页"), new Document.Section("Page 2", "第 2 页"));
        assertThat(fixed(pages)).containsExactly(
                new DocumentChunk("Page 1", "第 1 页"), new DocumentChunk("Page 2", "第 2 页"));
    }

    private List<DocumentChunk> fixed(List<Document.Section> sections) {
        var doc = new Document("sample", "memory", "id", "v1", null, null, sections, Map.of());
        return chunker.split(doc, new ChunkingConfig("FIXED", 800, 100, null), 8192);
    }

    private static byte[] zip(String xml) throws IOException {
        var output = new ByteArrayOutputStream();
        try (var zip = new ZipOutputStream(output)) {
            zip.putNextEntry(new ZipEntry("word/document.xml"));
            zip.write(xml.getBytes(UTF_8));
        }
        return output.toByteArray();
    }

    private static MockMultipartFile upload(String name, String body) {
        return new MockMultipartFile("file", name, "text/plain", body.getBytes(UTF_8));
    }
}
