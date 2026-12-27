package com.agentfoundry.session;

import java.util.List;

public interface ChannelExistenceLookup {

    List<Long> findExistingChannelIds();
}
