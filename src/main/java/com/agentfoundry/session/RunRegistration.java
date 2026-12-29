package com.agentfoundry.session;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import jakarta.annotation.PostConstruct;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.Objects;

@Service
class RunRegistration {
    private final ChatSessionMapper sessions;
    private final AgentRunMapper runs;

    RunRegistration(ChatSessionMapper sessions, AgentRunMapper runs) {
        this.sessions = sessions;
        this.runs = runs;
    }

    // The same row lock guards removal. Commit before the worker can start making external calls.
    @Transactional
    public void register(String sessionKey, AgentRunEntity run) {
        if (run.getOwnerUserId() != null
                && !Objects.equals(sessions.lockOwned(sessionKey, run.getOwnerUserId()), run.getSessionId())) {
            throw new BizException(ErrorCode.NOT_FOUND, "Playground 会话不存在");
        }
        runs.insert(run);
    }

    // Complete recovery before the web server and channel workers accept new runs.
    @PostConstruct
    void recover() {
        runs.failInterrupted();
    }
}
