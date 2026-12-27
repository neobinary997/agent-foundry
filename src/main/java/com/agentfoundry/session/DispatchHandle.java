package com.agentfoundry.session;

import java.util.concurrent.CompletionStage;

public interface DispatchHandle {

    long runId();

    long sessionId();

    String sessionKey();

    void cancel();

    CompletionStage<DispatchOutcome> completion();
}
