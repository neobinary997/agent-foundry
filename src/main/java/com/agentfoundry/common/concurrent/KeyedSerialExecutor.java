package com.agentfoundry.common.concurrent;

public interface KeyedSerialExecutor {

    boolean submit(String key, Runnable task);
}
