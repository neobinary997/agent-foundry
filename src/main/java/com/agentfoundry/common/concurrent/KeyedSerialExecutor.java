package com.agentfoundry.common.concurrent;

public interface KeyedSerialExecutor {

    boolean submit(String key, Runnable task);

    /** Returns true only if this exact task was removed before a worker claimed it. */
    default boolean remove(String key, Runnable task) { return false; }
}
