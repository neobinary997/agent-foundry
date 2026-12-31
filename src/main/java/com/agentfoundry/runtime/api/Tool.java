package com.agentfoundry.runtime.api;

/** Bound, authorized capability. Implementations must propagate cancellation to the underlying operation. */
public interface Tool {
    ToolDefinition definition();
    ToolResult execute(ToolCall call, int maxChars, CancellationToken token);

    /**
     * Commit tool-specific metadata after a result arrives, outside the timed worker.
     * Runs before the result is used. A failure stops the run. Read-only tools may receive concurrent callbacks.
     */
    default void onResult(ToolCall call, ToolResult result) {}

    /** Optional user-requested call, executed through the normal coordinator before inference. */
    default ToolCall initialCall() { return null; }
    /** Keep successful current-turn instructions intact during context compression. */
    default boolean retainResult() { return false; }

    default String name() { return definition().name(); }
    default String displayName() { return name(); }
    default boolean available() { return true; }
    /** A model may request a name after its quota has been exhausted. Never perform the operation here. */
    default ToolResult unavailableResult() { return new ToolResult(true, "工具当前不可用", 0); }
    default boolean parallelReadOnly() { return false; }
    default int timeoutSeconds() { return 30; }

    /** Hide arguments and raw results from history and events. Supply safe summaries in ToolResult if needed. */
    default boolean sensitive() { return false; }
}
