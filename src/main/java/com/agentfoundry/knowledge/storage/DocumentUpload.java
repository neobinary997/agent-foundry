package com.agentfoundry.knowledge.storage;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;

/** Both preview and ingestion accept the same files, including when bytes are never stored. */
public final class DocumentUpload {
    static final int MAX_BYTES = 10 * 1024 * 1024;

    private DocumentUpload() {}

    public static void validate(MultipartFile file) {
        String name = file.getOriginalFilename();
        if (name == null || !name.matches("(?i)[^/\\\\\\p{Cntrl}]{1,250}\\.(txt|md|pdf|docx)")) {
            throw new BizException(ErrorCode.BAD_REQUEST, "请上传文件名有效的 TXT、MD、PDF 或 DOCX 文件");
        }
        if (file.isEmpty() || file.getSize() > MAX_BYTES) {
            throw new BizException(ErrorCode.BAD_REQUEST, "原件不能为空或超过 10 MB");
        }
    }

    public static byte[] read(MultipartFile file) {
        validate(file);
        try (var input = file.getInputStream()) {
            byte[] bytes = input.readNBytes(MAX_BYTES + 1);
            if (bytes.length != file.getSize()) {
                throw new BizException(ErrorCode.BAD_REQUEST, "文件大小发生变化，请重新选择文件");
            }
            return bytes;
        } catch (IOException e) {
            throw new BizException(ErrorCode.BAD_REQUEST, "文件读取失败，请重新上传", e);
        }
    }
}
