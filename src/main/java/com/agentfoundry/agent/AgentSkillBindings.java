package com.agentfoundry.agent;

import com.agentfoundry.skill.SkillBindings;
import org.springframework.stereotype.Component;

@Component
record AgentSkillBindings(AgentMapper mapper) implements SkillBindings {
    @Override public long count(long skillId) { return mapper.countSkillBindings(skillId); }
    @Override public void detachAll(long skillId) { mapper.detachSkill(skillId); }
    @Override public boolean active(long agentId, long skillId) { return mapper.hasActiveSkill(agentId, skillId); }
}
