package com.agentfoundry.knowledge.document;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import org.apache.pdfbox.Loader;
import org.apache.pdfbox.pdmodel.PDPage;
import org.apache.pdfbox.text.PDFTextStripper;
import org.springframework.stereotype.Component;

import javax.xml.stream.XMLInputFactory;
import javax.xml.stream.XMLStreamConstants;
import javax.xml.stream.XMLStreamException;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.StringWriter;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

@Component
public class OfficeDocumentParser implements DocumentParser {
    private static final int MAX_CHARACTERS = 2_000_000;
    private static final int MAX_XML_BYTES = 16 * 1024 * 1024;

    @Override
    public List<Document.Section> parse(String filename, byte[] bytes) {
        try {
            List<Document.Section> sections = switch (filename.substring(filename.lastIndexOf('.') + 1).toLowerCase(Locale.ROOT)) {
                case "txt", "md" -> text(StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString());
                case "docx" -> text(word(bytes));
                case "pdf" -> pdf(bytes);
                default -> throw invalid("不支持的文档格式");
            };
            if (sections.stream().allMatch(s -> s.text().isBlank())) {
                throw invalid("未提取到正文，请检查文件是否为空或扫描件");
            }
            return sections;
        } catch (BizException e) {
            throw e;
        } catch (IOException | XMLStreamException | RuntimeException e) {
            throw invalid("解析失败，请检查文件格式、加密状态或 UTF-8 编码");
        }
    }

    private List<Document.Section> text(String value) {
        if (value.length() > MAX_CHARACTERS) throw invalid("正文过长，请拆分文档");
        if (value.indexOf(0) >= 0) throw invalid("正文含无效字符");
        String content = value.replaceFirst("^\uFEFF", "").replace("\r\n", "\n").replace('\r', '\n');
        return List.of(new Document.Section(content, null));
    }

    private List<Document.Section> pdf(byte[] bytes) throws IOException {
        try (var pdf = Loader.loadPDF(bytes)) {
            if (pdf.getNumberOfPages() > 1000 || !pdf.getCurrentAccessPermission().canExtractContent()) {
                throw invalid("PDF 超过 1000 页或不允许提取内容");
            }
            var pages = new ArrayList<Document.Section>();
            StringWriter page = new StringWriter();
            PDFTextStripper stripper = new PDFTextStripper() {
                private int total;

                @Override
                protected void endPage(PDPage pdPage) throws IOException {
                    super.endPage(pdPage);
                    total += page.getBuffer().length();
                    if (total > MAX_CHARACTERS) throw invalid("正文过长，请拆分文档");
                    String body = page.toString().replace("\u0000", "").strip();
                    if (!body.isEmpty()) pages.add(new Document.Section(body, "第 " + getCurrentPageNo() + " 页"));
                    page.getBuffer().setLength(0);
                }
            };
            stripper.writeText(pdf, page);
            return pages;
        }
    }

    private String word(byte[] bytes) throws IOException, XMLStreamException {
        // Read only the document body. Count skipped entries too, since ZIP streams inflate them.
        try (var zip = new ZipInputStream(new ByteArrayInputStream(bytes))) {
            int remaining = MAX_XML_BYTES;
            int entries = 0;
            for (ZipEntry entry; (entry = zip.getNextEntry()) != null;) {
                if (++entries > 2048) throw invalid("文档包含过多条目");
                if ("word/document.xml".equals(entry.getName())) {
                    byte[] body = zip.readNBytes(remaining + 1);
                    if (body.length > remaining) throw invalid("文档解压后过大");
                    return extractBody(body);
                }
                remaining -= (int) zip.skip((long) remaining + 1);
                if (remaining < 0) throw invalid("文档解压后过大");
            }
        }
        throw invalid("未找到 Word 正文");
    }

    private String extractBody(byte[] body) throws XMLStreamException {
        var factory = XMLInputFactory.newDefaultFactory();
        factory.setProperty(XMLInputFactory.SUPPORT_DTD, false);
        factory.setProperty(XMLInputFactory.IS_SUPPORTING_EXTERNAL_ENTITIES, false);
        var reader = factory.createXMLStreamReader(new ByteArrayInputStream(body));
        StringBuilder text = new StringBuilder();
        try {
            while (reader.hasNext()) {
                int event = reader.next();
                if (event == XMLStreamConstants.DTD) throw invalid("不支持外部文档声明");
                if (event == XMLStreamConstants.START_ELEMENT) {
                    switch (reader.getLocalName()) {
                        case "t" -> text.append(reader.getElementText());
                        case "tab" -> text.append('\t');
                        case "br" -> text.append('\n');
                    }
                } else if (event == XMLStreamConstants.END_ELEMENT && reader.getLocalName().equals("p")) {
                    text.append('\n');
                }
                if (text.length() > MAX_CHARACTERS) throw invalid("正文过长，请拆分文档");
            }
        } finally {
            reader.close();
        }
        return text.toString();
    }

    private static BizException invalid(String message) {
        return new BizException(ErrorCode.BAD_REQUEST, message);
    }
}
