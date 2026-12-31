package com.agentfoundry.skill;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.skill.SkillDirectory.Summary;
import com.agentfoundry.skill.SkillPackage.File;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;

import static java.nio.charset.StandardCharsets.UTF_8;

@Service
public class SkillAdminService {
    public record Input(@NotNull @Size(max = 255) String path, @Size(max = SkillPackage.MAX_RESOURCE) String content) {}
    public record Save(@NotNull @Size(max = SkillPackage.MAX_MARKDOWN) String markdown,
                       @NotNull @Size(max = SkillPackage.MAX_FILES) List<@NotNull @Valid Input> resources,
                       @NotNull Boolean enabled, Integer version, Boolean previousEnabled) {}
    public record Resource(String path, String content, int size) {}
    public record Detail(long id, String name, String description, boolean enabled, int version,
                         int resourceCount, String markdown, List<Resource> resources) {}
    public record Download(String name, byte[] bytes) {}

    private final SkillMapper mapper;
    private final SkillBindings bindings;

    SkillAdminService(SkillMapper mapper, SkillBindings bindings) {
        this.mapper = mapper;
        this.bindings = bindings;
    }

    public List<Summary> list(String keyword, Boolean enabled) {
        return mapper.list(keyword == null || keyword.isBlank() ? null : keyword.strip(), enabled);
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public Detail detail(long id) {
        var row = require(id, false);
        var files = mapper.files(id, row.version()).stream().map(file -> new Resource(file.path(),
                file.readable() ? SkillPackage.text(file.content()) : null, file.content().length)).toList();
        return new Detail(id, row.name(), row.description(), row.enabled(), row.version(), row.resourceCount(),
                mapper.markdown(id, row.version(), false), files);
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public Download export(long id) {
        var row = require(id, false);
        return new Download(row.name(), SkillArchive.write(row.name(), mapper.markdown(id, row.version(), false),
                mapper.files(id, row.version())));
    }

    @Transactional
    public Detail save(Long id, Save input) {
        var binaries = new HashMap<String, File>();
        int version = 1;
        if (id != null) {
            var old = require(id, true);
            if (input.version() == null || old.version() != input.version()
                    || !Boolean.valueOf(old.enabled()).equals(input.previousEnabled()))
                throw new BizException(ErrorCode.CONFLICT, "技能已修改，请重新打开后编辑");
            version = old.version() + 1;
            if (input.resources().stream().anyMatch(resource -> resource.content() == null)) {
                for (var file : mapper.files(id, old.version())) {
                    if (!file.readable()) binaries.put(file.path(), file);
                }
            }
        }
        var files = new ArrayList<File>();
        int remaining = SkillPackage.MAX_TOTAL;
        for (var resource : input.resources()) {
            File file;
            if (resource.content() == null) {
                var previous = binaries.get(resource.path());
                if (previous == null) throw SkillPackage.invalid("只能保留当前版本已有的二进制文件");
                file = previous;
            } else {
                if (resource.content().indexOf(0) >= 0) throw SkillPackage.invalid("文本资源含无效字符");
                file = new File(resource.path(), resource.content().getBytes(UTF_8), true);
            }
            remaining -= file.content().length;
            if (remaining < 0) throw SkillPackage.invalid("资源总大小超出限制");
            files.add(file);
        }
        var pack = SkillPackage.parse(input.markdown(), files);
        if (id == null) return create(pack, input.enabled());
        mapper.update(id, pack.name(), pack.description(), input.enabled(), files.size());
        return publish(id, version, pack);
    }

    @Transactional
    public Detail importPackage(SkillPackage pack) {
        return create(pack, false);
    }

    private Detail create(SkillPackage pack, boolean enabled) {
        long id = mapper.create(pack.name(), pack.description(), enabled, pack.resources().size());
        return publish(id, 1, pack);
    }

    private Detail publish(long id, int version, SkillPackage pack) {
        mapper.addVersion(id, version, pack.markdown());
        if (!pack.resources().isEmpty()) mapper.addFiles(id, version, pack.resources());
        return detail(id);
    }

    @Transactional
    public void toggle(long id, boolean enabled, int version) {
        var old = require(id, true);
        if (old.version() != version || old.enabled() == enabled)
            throw new BizException(ErrorCode.CONFLICT, "技能已修改，请刷新后重试");
        mapper.toggle(id, enabled);
    }

    public long bindingCount(long id) {
        require(id, false);
        return bindings.count(id);
    }

    @Transactional
    public void delete(long id) {
        if (mapper.delete(id) == 0) throw missing();
        bindings.detachAll(id);
        mapper.deleteFiles(id);
        mapper.deleteVersions(id);
    }

    private Summary require(long id, boolean lock) {
        var row = mapper.find(id, lock);
        if (row == null) throw missing();
        return row;
    }

    private static BizException missing() {
        return new BizException(ErrorCode.NOT_FOUND, "技能不存在");
    }
}
