package com.agentfoundry.session;

import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.AgentEventListener;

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
