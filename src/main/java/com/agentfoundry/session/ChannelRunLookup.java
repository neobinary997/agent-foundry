package com.agentfoundry.session;

import java.util.Collection;
import java.util.Map;

public interface ChannelRunLookup {

    Map<Long, String> findSessionKeysByRunIds(Collection<Long> runIds);
}
