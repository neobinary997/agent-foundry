package com.agentfoundry.skill;

import org.springframework.web.multipart.MultipartFile;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.zip.CRC32;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;
import java.util.zip.ZipOutputStream;

import static com.agentfoundry.skill.SkillPackage.*;
import static java.nio.charset.StandardCharsets.UTF_8;

/** Only the archive itself gets a private temporary file. Entries are always inert bytes. */
final class SkillArchive {
    private SkillArchive() {}

    static SkillPackage read(MultipartFile file) {
        if (file == null || file.isEmpty() || file.getSize() > 10 * 1024 * 1024)
            throw invalid("请上传不超过 10 MB 的 ZIP 文件");
        try {
            var tmp = Files.createTempFile("skill-", ".zip");
            try {
                file.transferTo(tmp);
                try (var zip = new ZipFile(tmp.toFile(), UTF_8)) {
                    return readFiles(zip);
                }
            } finally {
                Files.deleteIfExists(tmp);
            }
        } catch (IOException | IllegalArgumentException ex) {
            throw invalid("无法读取 ZIP，请检查压缩包及文件名编码");
        }
    }

    private static SkillPackage readFiles(ZipFile zip) throws IOException {
        if (zip.size() > 512) throw invalid("ZIP 条目过多");
        var files = new LinkedHashMap<String, byte[]>();
        var seen = new HashSet<String>();
        var entries = zip.entries();
        int total = 0;
        while (entries.hasMoreElements()) {
            var entry = entries.nextElement();
            String path = entry.getName();
            if (!seen.add(path)) throw invalid("ZIP 文件路径重复");
            if (path.startsWith("__MACOSX/") || path.equals(".DS_Store") || path.endsWith("/.DS_Store")) continue;
            if (entry.isDirectory()) {
                validatePath(path.substring(0, path.length() - 1));
                continue;
            }
            if (files.size() > MAX_FILES) throw invalid("资源不能超过 128 个文件");
            int limit = Math.min(MAX_RESOURCE, MAX_TOTAL - total);
            if (entry.getSize() > limit) throw invalid("ZIP 超出单文件 2 MB 或总计 8 MB 的解压限制");
            try (var in = zip.getInputStream(entry)) {
                byte[] bytes = in.readNBytes(limit + 1);
                var crc = new CRC32();
                crc.update(bytes);
                if (bytes.length > limit || bytes.length != entry.getSize() || crc.getValue() != entry.getCrc())
                    throw invalid("ZIP 文件大小或校验值异常");
                files.put(path, bytes);
                total += bytes.length;
            }
        }
        String main = files.containsKey("SKILL.md") ? "SKILL.md" : files.keySet().stream()
                .filter(key -> key.endsWith("/SKILL.md") && key.indexOf('/') == key.lastIndexOf('/'))
                .findFirst().orElseThrow(() -> invalid("ZIP 根目录或唯一顶层目录下须包含 SKILL.md"));
        String prefix = main.substring(0, main.length() - "SKILL.md".length());
        String markdown = text(files.remove(main));
        var resources = new ArrayList<File>();
        for (var entry : files.entrySet()) {
            if (!entry.getKey().startsWith(prefix)) throw invalid("ZIP 只能包含一个技能目录");
            resources.add(File.of(entry.getKey().substring(prefix.length()), entry.getValue()));
        }
        SkillPackage result = parse(markdown, resources);
        if (!prefix.isEmpty() && !prefix.equals(result.name() + "/")) throw invalid("技能目录名必须与 name 一致");
        return result;
    }

    static byte[] write(String name, String markdown, Iterable<File> resources) {
        var bytes = new ByteArrayOutputStream();
        try (var zip = new ZipOutputStream(bytes, UTF_8)) {
            put(zip, name + "/SKILL.md", markdown.getBytes(UTF_8));
            for (var file : resources) put(zip, name + "/" + file.path(), file.content());
        } catch (IOException ex) {
            throw new IllegalStateException("技能导出失败", ex);
        }
        return bytes.toByteArray();
    }

    private static void put(ZipOutputStream zip, String path, byte[] data) throws IOException {
        zip.putNextEntry(new ZipEntry(path));
        zip.write(data);
        zip.closeEntry();
    }
}
