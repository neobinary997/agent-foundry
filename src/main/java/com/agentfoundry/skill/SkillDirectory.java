package com.agentfoundry.skill;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Set;

@Service
public class SkillDirectory {
    public record Summary(long id, String name, String description, boolean enabled, int version, int resourceCount) {}
    public record Instructions(String body, List<String> paths) {}

    private final SkillMapper mapper;
    private final SkillBindings bindings;

    SkillDirectory(SkillMapper mapper, SkillBindings bindings) {
        this.mapper = mapper;
        this.bindings = bindings;
    }

    public List<Summary> enabled(List<Long> ids) {
        return ids.isEmpty() ? List.of() : mapper.byIds(ids, false);
    }

    public void lockForBinding(List<Long> ids, Set<Long> existing) {
        if (ids.isEmpty()) return;
        var rows = mapper.byIds(ids, true);
        if (rows.size() != ids.size() || rows.stream().anyMatch(s -> !s.enabled() && !existing.contains(s.id())))
            throw SkillPackage.invalid("技能不存在、已停用或绑定重复");
    }

    @Transactional(readOnly = true)
    public Instructions load(long agentId, Summary skill) {
        if (!bindings.active(agentId, skill.id())) return null;
        String markdown = mapper.markdown(skill.id(), skill.version(), true);
        if (markdown == null) return null;
        return new Instructions(SkillPackage.instructions(markdown), mapper.paths(skill.id(), skill.version()));
    }

    public String read(long agentId, Summary skill, String path) {
        if (!bindings.active(agentId, skill.id())) return null;
        var file = mapper.read(skill.id(), skill.version(), path);
        return file == null ? null : SkillPackage.text(file.content());
    }
}
