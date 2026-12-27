package com.agentfoundry.session;

import org.springframework.stereotype.Component;

import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

@Component
class DefaultChannelRunLookup implements ChannelRunLookup {

    private final AgentRunMapper runMapper;

    DefaultChannelRunLookup(AgentRunMapper runMapper) {
        this.runMapper = runMapper;
    }

    @Override
    public Map<Long, String> findSessionKeysByRunIds(Collection<Long> runIds) {
        if (runIds == null || runIds.isEmpty()) {
            return Map.of();
        }
        List<Long> ids = runIds.stream().filter(id -> id != null && id > 0).distinct().toList();
        if (ids.isEmpty()) {
            return Map.of();
        }
        Map<Long, String> result = new LinkedHashMap<>();
        for (AgentRunMapper.RunSessionKey row : runMapper.findSessionKeysByRunIds(ids)) {
            if (row.sessionKey() != null) {
                result.put(row.runId(), row.sessionKey());
            }
        }
        return result;
    }
}
