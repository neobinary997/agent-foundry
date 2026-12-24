package com.agentfoundry.knowledge.storage;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.UUID;

@Component
public class LocalFileStorage implements FileStorage {
    static final int MAX_BYTES = 10 * 1024 * 1024;
    private final Path root;

    public LocalFileStorage(@Value("${storage.directory:./data/uploads}") Path directory) throws IOException {
        Path dir = directory.toAbsolutePath().normalize();
        Path publicDir = Path.of("public").toAbsolutePath();
        root = Files.createDirectories(dir).toRealPath();
        if (dir.startsWith(publicDir) || (Files.exists(publicDir) && root.startsWith(publicDir.toRealPath()))) {
            throw new IllegalArgumentException("原件存储目录不能位于公开静态目录");
        }
    }

    @Override
    public String save(MultipartFile file) {
        String name = file.getOriginalFilename();
        if (name == null || !name.matches("(?i)[^/\\\\\\p{Cntrl}]{1,250}\\.(txt|md|pdf|docx)")) {
            throw new BizException(ErrorCode.BAD_REQUEST, "请上传文件名有效的 TXT、MD、PDF 或 DOCX 文件");
        }
        if (file.isEmpty() || file.getSize() > MAX_BYTES) {
            throw new BizException(ErrorCode.BAD_REQUEST, "原件不能为空或超过 10 MB");
        }
        String key = UUID.randomUUID().toString();
        Path target = resolve(key);
        try (var input = file.getInputStream()) {
            try (var output = Files.newOutputStream(target, StandardOpenOption.CREATE_NEW)) {
                input.transferTo(output);
            }
            return key;
        } catch (IOException e) {
            if (!(e instanceof java.nio.file.FileAlreadyExistsException)) {
                try {
                    Files.deleteIfExists(target);
                } catch (IOException cleanup) {
                    e.addSuppressed(cleanup);
                }
            }
            throw new BizException(ErrorCode.INTERNAL_ERROR, "写入原件失败，请检查存储目录和磁盘空间", e);
        }
    }

    @Override
    public byte[] read(String key) {
        try (var input = Files.newInputStream(resolve(key), LinkOption.NOFOLLOW_LINKS)) {
            byte[] bytes = input.readNBytes(MAX_BYTES + 1);
            if (bytes.length == 0 || bytes.length > MAX_BYTES) {
                throw new BizException(ErrorCode.BAD_REQUEST, "原件大小无效");
            }
            return bytes;
        } catch (IOException e) {
            throw new BizException(ErrorCode.INTERNAL_ERROR, "无法读取原件，请检查存储目录与备份", e);
        }
    }

    @Override
    public void delete(String key) {
        try {
            Files.deleteIfExists(resolve(key));
        } catch (IOException e) {
            throw new BizException(ErrorCode.INTERNAL_ERROR, "删除原件失败，请检查存储目录", e);
        }
    }

    private Path resolve(String key) {
        if (key == null || !key.matches("[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")) {
            throw new BizException(ErrorCode.BAD_REQUEST, "原件存储标识无效");
        }
        return root.resolve(key);
    }
}
