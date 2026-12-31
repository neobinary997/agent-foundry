package com.agentfoundry.skill;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import org.yaml.snakeyaml.DumperOptions;
import org.yaml.snakeyaml.LoaderOptions;
import org.yaml.snakeyaml.Yaml;
import org.yaml.snakeyaml.constructor.SafeConstructor;
import org.yaml.snakeyaml.error.YAMLException;
import org.yaml.snakeyaml.representer.Representer;

import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

import static java.nio.charset.StandardCharsets.UTF_8;

/** The original Markdown and file bytes are authoritative for export. Never interpret executable metadata. */
record SkillPackage(String name, String description, String markdown, List<File> resources) {
    static final int MAX_MARKDOWN = 128 * 1024;
    static final int MAX_RESOURCE = 2 * 1024 * 1024;
    static final int MAX_TOTAL = 8 * 1024 * 1024;
    static final int MAX_FILES = 128;
    private static final Pattern HEADER = Pattern.compile("\\A\\uFEFF?---[ \\t]*\\r?\\n(.*?)^---[ \\t]*(?:\\r?\\n|\\z)",
            Pattern.MULTILINE | Pattern.DOTALL);
    private static final Pattern NAME = Pattern.compile("[\\p{Ll}\\p{Lo}\\p{Nd}]+(?:-[\\p{Ll}\\p{Lo}\\p{Nd}]+)*");

    record File(String path, byte[] content, boolean readable) {
        static File of(String path, byte[] bytes) {
            return new File(path, bytes, text(bytes) != null);
        }
    }

    static SkillPackage parse(String markdown, List<File> resources) {
        if (markdown == null || markdown.length() > MAX_MARKDOWN || markdown.indexOf(0) >= 0)
            throw invalid("请提供有效的 SKILL.md");
        int total = markdown.getBytes(UTF_8).length;
        if (total > MAX_MARKDOWN) throw invalid("SKILL.md 不能超过 128 KB");
        var header = HEADER.matcher(markdown);
        if (!header.find() || markdown.substring(header.end()).isBlank())
            throw invalid("SKILL.md 需要以 --- 包围的 YAML 元数据和非空 Markdown 指令");
        var options = new LoaderOptions();
        options.setAllowDuplicateKeys(false);
        options.setMaxAliasesForCollections(0);
        options.setNestingDepthLimit(12);
        options.setCodePointLimit(MAX_MARKDOWN);
        Object data;
        try {
            var dumper = new DumperOptions();
            data = new Yaml(new SafeConstructor(options), new Representer(dumper), dumper, options).load(header.group(1));
        } catch (YAMLException | IllegalArgumentException e) {
            throw invalid("SKILL.md 的 YAML 元数据无效，请检查格式和重复字段");
        }
        if (!(data instanceof Map<?, ?> meta)) throw invalid("技能元数据须为键值对");
        String name = field(meta, "name", 64);
        if (!NAME.matcher(name).matches()) throw invalid("name 仅允许小写字母、数字和单个连接短横线");
        String description = field(meta, "description", 1024);
        if (meta.containsKey("compatibility")) field(meta, "compatibility", 500);
        if (meta.containsKey("metadata") && !(meta.get("metadata") instanceof Map<?, ?>))
            throw invalid("metadata 必须是键值对");
        if (resources.size() > MAX_FILES) throw invalid("资源不能超过 128 个文件");
        Set<String> paths = new HashSet<>();
        paths.add("skill.md");
        for (File file : resources) {
            validatePath(file.path());
            String key = file.path().toLowerCase(Locale.ROOT);
            if (!paths.add(key)) throw invalid("文件路径重复或与 SKILL.md 冲突");
            if (file.content().length > MAX_RESOURCE) throw invalid("单个资源不能超过 2 MB");
            total += file.content().length;
            if (total > MAX_TOTAL) throw invalid("技能包解压后不能超过 8 MB");
        }
        for (String path : paths) {
            for (int i = path.indexOf('/'); i >= 0; i = path.indexOf('/', i + 1)) {
                if (paths.contains(path.substring(0, i))) throw invalid("资源文件与目录重名");
            }
        }
        return new SkillPackage(name, description, markdown, List.copyOf(resources));
    }

    static String instructions(String markdown) {
        var header = HEADER.matcher(markdown);
        if (!header.find()) throw invalid("SKILL.md 缺少元数据");
        return markdown.substring(header.end()).strip();
    }

    private static String field(Map<?, ?> meta, String key, int limit) {
        if (!(meta.get(key) instanceof String value) || value.isBlank() || value.indexOf(0) >= 0
                || value.codePointCount(0, value.length()) > limit)
            throw invalid(key + " 必须是 1 至 " + limit + " 个字符的非空文本");
        return value;
    }

    private static final Set<String> RESERVED = Set.of(".git", ".svn", ".hg", ".ssh", ".aws", ".ds_store",
            "__macosx", ".npmrc", ".netrc", ".env", "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa");

    static void validatePath(String path) {
        if (path == null || path.length() > 255 || path.contains("\\") || path.contains(":")
                || path.chars().anyMatch(Character::isISOControl)) throw invalid("资源路径无效或超过 255 字符");
        for (String part : path.split("/", -1)) {
            String lower = part.toLowerCase(Locale.ROOT);
            if (RESERVED.contains(lower) || lower.startsWith(".env.") && !lower.equals(".env.example")
                    || lower.endsWith(".pem") || lower.endsWith(".p12") || lower.endsWith(".key"))
                throw invalid("技能包不能包含环境配置、密钥或版本管理目录，请移除后重试");
            if (part.isBlank() || !part.equals(part.strip()) || part.equals(".") || part.equals(".."))
                throw invalid("请使用技能包内的相对文件路径");
        }
    }

    static String text(byte[] bytes) {
        try {
            String value = UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString();
            return value.indexOf(0) < 0 ? value : null;
        } catch (CharacterCodingException e) {
            return null;
        }
    }

    static BizException invalid(String message) {
        return new BizException(ErrorCode.BAD_REQUEST, message);
    }
}
