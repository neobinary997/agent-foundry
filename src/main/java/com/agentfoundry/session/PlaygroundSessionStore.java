package com.agentfoundry.session;

import java.util.List;

public interface PlaygroundSessionStore {

    List<PlaygroundSessionSummary> listSessions(long ownerUserId, Long agentId, int limit);

    PlaygroundSessionSummary createSession(long ownerUserId, long agentId, String title);

    PlaygroundHistory history(long ownerUserId, String sessionKey, int limit, Long beforeId, Long afterId);

    void clearMessages(long ownerUserId, String sessionKey);

    void deleteSession(long ownerUserId, String sessionKey);
}
