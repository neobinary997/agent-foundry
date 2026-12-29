package com.agentfoundry.session;

import java.util.List;

/** 按消息 ID 升序。增量页的开头可以是上个未结束轮次的新结果。 */
public record PlaygroundHistory(List<ChatMessageView> items, boolean hasMore, boolean reset) {}
