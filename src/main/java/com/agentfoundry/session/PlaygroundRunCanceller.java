package com.agentfoundry.session;

public interface PlaygroundRunCanceller {

    boolean cancelPlaygroundRun(long runId, long ownerUserId);
}
