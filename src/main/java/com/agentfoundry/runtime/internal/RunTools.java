package com.agentfoundry.runtime.internal;

import com.agentfoundry.runtime.api.CancellationToken;
import com.agentfoundry.runtime.api.Tool;
import com.agentfoundry.runtime.api.ToolCall;
import com.agentfoundry.runtime.api.ToolDefinition;
import com.agentfoundry.runtime.api.ToolResult;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CancellationException;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** Each definition has exactly one execution target for the duration of a run. */
final class RunTools {
    private final Map<String, Tool> tools = new LinkedHashMap<>();

    RunTools(List<Tool> capabilities) {
        for (var tool : capabilities) {
            String key = tool.definition().name();
            if (key == null || key.isBlank() || tool.timeoutSeconds() <= 0 || tools.putIfAbsent(key, tool) != null) {
                throw new IllegalArgumentException("工具名称重复、为空或超时配置无效");
            }
        }
    }

    int slot(String name) {
        int index = 0;
        for (var key : tools.keySet()) {
            if (key.equals(name)) return index;
            index++;
        }
        return -1;
    }

    List<ToolDefinition> definitions() {
        return tools.values().stream().filter(Tool::available).map(Tool::definition).toList();
    }

    boolean retainResult(String name) {
        var tool = tools.get(name);
        return tool != null && tool.retainResult();
    }

    boolean sensitive(String name) {
        var tool = tools.get(name);
        return tool != null && tool.sensitive();
    }

    ToolCall forHistory(ToolCall call) {
        return sensitive(call.name()) || !tools.containsKey(call.name())
                ? new ToolCall(call.id(), call.name(), "{}") : call;
    }

    String toolName(ToolCall call) {
        var tool = tools.get(call.name());
        return tool == null ? call.name() : tool.name();
    }

    String displayName(ToolCall call) {
        var tool = tools.get(call.name());
        return tool == null ? call.name() : tool.displayName();
    }

    boolean isParallelReadOnly(ToolCall call) {
        var tool = tools.get(call.name());
        return tool != null && tool.parallelReadOnly();
    }

    ToolResult execute(ToolCall call, int maxChars, CancellationToken parent) {
        Tool tool = tools.get(call.name());
        if (tool == null) return new ToolResult(true, "未找到已注册的工具", 0).withInvocation(false);
        long start = System.nanoTime();
        var child = new CancellationToken();
        var task = new FutureTask<>(() -> tool.available()
                ? tool.execute(call, maxChars, child) : tool.unavailableResult().withInvocation(false));
        Runnable cancel = () -> {
            child.cancel();
            task.cancel(true);
        };
        ToolResult result;
        parent.onCancel(cancel);
        try {
            if (!parent.isCancelled()) Thread.startVirtualThread(task);
            result = task.get(tool.timeoutSeconds(), TimeUnit.SECONDS);
        } catch (TimeoutException e) {
            return new ToolResult(true, "工具调用超时，执行结果未知，请先核对结果再重试", elapsed(start)).withInvocation(null);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return new ToolResult(true, "工具调用已中断", elapsed(start)).withInvocation(null);
        } catch (CancellationException e) {
            return new ToolResult(true, "工具调用已取消", elapsed(start)).withInvocation(null);
        } catch (ExecutionException e) {
            if (e.getCause() instanceof Error error) throw error;
            return new ToolResult(true, "工具调用失败，执行结果未知，请先核对结果再重试", elapsed(start)).withInvocation(null);
        } finally {
            parent.removeOnCancel(cancel);
            if (!task.isDone()) cancel.run();
        }

        if (!parent.isCancelled()) tool.onResult(call, result);
        String history = result.historyContent();
        String preview = result.preview();
        if (tool.sensitive()) {
            if (result.content().equals(history)) history = "";
            if (result.content().equals(preview)) preview = "";
        }
        return new ToolResult(result.isError(), limit(result.content(), maxChars), result.durationMs(),
                limit(history, maxChars), preview, result.content().length() > maxChars ? Boolean.TRUE : result.truncated(),
                result.invoked());
    }

    private static long elapsed(long start) {
        return TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start);
    }

    private static String limit(String text, int maxChars) {
        if (text.length() <= maxChars) return text;
        int end = Character.isHighSurrogate(text.charAt(maxChars - 1)) ? maxChars - 1 : maxChars;
        return text.substring(0, end);
    }
}
