package com.agentfoundry.skill;

import com.agentfoundry.skill.SkillDirectory.Summary;
import com.agentfoundry.skill.SkillPackage.File;
import org.apache.ibatis.annotations.Mapper;

import java.util.List;

@Mapper
interface SkillMapper {
    List<Summary> list(String keyword, Boolean enabled);
    List<Summary> byIds(List<Long> ids, boolean lock);
    Summary find(long id, boolean lock);
    String markdown(long id, int version, boolean enabledOnly);
    List<File> files(long id, int version);
    List<String> paths(long id, int version);
    File read(long id, int version, String path);
    long create(String name, String description, boolean enabled, int count);
    void update(long id, String name, String description, boolean enabled, int count);
    int toggle(long id, boolean enabled);
    void addVersion(long id, int version, String markdown);
    void addFiles(long id, int version, List<File> files);
    void deleteFiles(long id);
    void deleteVersions(long id);
    int delete(long id);
}
