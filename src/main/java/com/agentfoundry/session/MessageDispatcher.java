package com.agentfoundry.session;

import com.agentfoundry.common.concurrent.CancellationToken;
import com.agentfoundry.runtime.AgentEventListener;

public interface MessageDispatcher {

    default DispatchHandle dispatch(InboundMessage inbound, AgentEventListener listener) {
        return dispatch(inbound, listener, null);
    }

    DispatchHandle dispatch(
            InboundMessage inbound,
            AgentEventListener listener,
            CancellationToken cancellationToken
    );
}
