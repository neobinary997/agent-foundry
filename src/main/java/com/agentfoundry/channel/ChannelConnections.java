package com.agentfoundry.channel;

import org.springframework.stereotype.Component;

import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

@Component
public class ChannelConnections {
    private record Entry(ChannelConnection connection, boolean ready) {
    }

    private final Map<Long, Entry> entries = new ConcurrentHashMap<>();

    boolean hasConnection(long id) {
        return entries.containsKey(id);
    }

    public ChannelConnection connected(long id) {
        Entry entry = entries.get(id);
        return entry != null && entry.ready() ? entry.connection() : null;
    }

    public boolean current(long id, ChannelConnection connection) {
        Entry entry = entries.get(id);
        return entry != null && entry.connection() == connection;
    }

    void register(long id, ChannelConnection connection, boolean ready) {
        entries.put(id, new Entry(connection, ready));
    }

    void disconnect(long id) {
        Entry old = entries.remove(id);
        if (old != null) {
            old.connection().close();
        }
    }
}
