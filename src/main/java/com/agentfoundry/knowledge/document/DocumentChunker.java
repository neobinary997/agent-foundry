package com.agentfoundry.knowledge.document;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import org.springframework.stereotype.Component;

import java.util.ArrayList;
import java.util.List;

@Component
public class DocumentChunker {
    public List<DocumentChunk> split(Document doc, int chunkSize, int overlap) {
        if (chunkSize <= 0 || overlap < 0 || overlap >= chunkSize) {
            throw new BizException(ErrorCode.BAD_REQUEST, "分片大小必须大于重叠长度，重叠长度不能为负");
        }
        List<DocumentChunk> result = new ArrayList<>();
        long totalChars = 0;
        for (Document.Section section : doc.sections()) {
            int[] text = section.text().codePoints().toArray();
            int paragraph = 1;
            for (int start = 0; start < text.length;) {
                int end = Math.min(start + chunkSize, text.length);
                if (end < text.length) {
                    // Prefer a nearby line break, but always advance beyond the overlap.
                    int minEnd = start + Math.max(chunkSize / 2, overlap + 1);
                    for (int i = end; i >= minEnd; i--) {
                        if (text[i - 1] == '\n') {
                            end = i;
                            break;
                        }
                    }
                }
                String content = new String(text, start, end - start).strip();
                if (!content.isEmpty()) {
                    String location = section.location() == null ? "第 " + paragraph + " 段" : section.location();
                    result.add(new DocumentChunk(content, location));
                    totalChars += content.length();
                    if (result.size() > 10000 || totalChars > 4_000_000) {
                        throw new BizException(ErrorCode.BAD_REQUEST, "分片过多，请调大分片长度或拆分文档");
                    }
                }
                if (end == text.length) break;
                int next = end - overlap;
                for (int i = start; i < next; i++) if (text[i] == '\n') paragraph++;
                start = next;
            }
        }
        if (result.isEmpty()) throw new BizException(ErrorCode.BAD_REQUEST, "文档无可用正文");
        return result;
    }
}
