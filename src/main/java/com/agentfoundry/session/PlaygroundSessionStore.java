package com.agentfoundry.session;

import java.util.List;

public interface PlaygroundSessionStore {

    List<PlaygroundSessionSummary> listSessions(long ownerUserId, Long agentId, int limit);

    PlaygroundSessionSummary createSession(long ownerUserId, long agentId, String title);

    List<ChatMessageView> listMessages(long ownerUserId, String sessionKey);

    void clearMessages(long ownerUserId, String sessionKey);

    void deleteSession(long ownerUserId, String sessionKey);
}
