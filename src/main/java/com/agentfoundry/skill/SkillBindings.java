package com.agentfoundry.skill;

/** Implemented by the owner of Agent bindings. */
public interface SkillBindings {
    long count(long skillId);
    void detachAll(long skillId);
    boolean active(long agentId, long skillId);
}
