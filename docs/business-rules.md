# 业务规则

## 配置与删除保护

停用会阻止新任务使用相关配置，已有引用仍然有效。删除前按下表处理依赖。

| 对象 | 使用条件 | 删除前 |
| --- | --- | --- |
| 厂商与模型 | 同一厂商内模型编码唯一。运行时厂商和模型都须启用 | 先解除 Agent 对模型的引用，再删除模型。厂商下不能留有模型 |
| MCP 服务 | Agent 可绑定多个服务，也可不绑定。工具可见范围按[白名单](design/mcp-integration.md#工具权限)决定 | 解除所有 Agent 绑定 |
| Agent | 当前只开放 `NATIVE`，须绑定一个具体模型。未绑定工具时可纯对话 | 解除所有渠道绑定 |
| 渠道 | 默认停用，可先启用再绑定。每个渠道最多绑定一个 Agent，多个渠道可共用 Agent | 停用渠道并处理积压、排队和运行中的消息 |

## 消息触发与会话隔离

| 入口 | 触发条件 | 会话键 |
| --- | --- | --- |
| 飞书私聊 | 用户发送有效文本，按发送人隔离 | `{channelId}:DM:{senderOpenId}` |
| 飞书群聊 | 仅显式 @ 当前机器人的文本。同群成员共享上下文 | `{channelId}:GROUP:{chatId}` |
| Playground | 管理员提交消息，校验会话来源、Agent 归属及非空会话标识 | `PLAYGROUND:{agentId}:{playgroundSessionId}` |

群聊只移除当前机器人的 @ 占位符。向模型提供发言人前缀，保留原始正文。未 @ 当前机器人的群消息不进入历史。机器人自身、系统事件和非文本消息不触发 Agent。

## 积压与补跑

渠道未绑定 Agent 或绑定的 Agent 停用时，有效消息只留在收件箱。此时还没有对话历史或 Run。模型或厂商停用属于配置错误，不触发这套补跑机制。

| 情况 | 处理 |
| --- | --- |
| 同一会话尚有名额 | 登记为 `PENDING_AGENT`，排队发送提示。每个会话最多积压 10 条 |
| 已满或超过有效期 | 满额后新消息记为 `IGNORED`。积压从接收起超过 24 小时转为 `EXPIRED` |
| 绑定、重新启用 Agent 或恢复连接 | 渠道已启用且连接就绪时，按入库顺序将有效积压交给当前可用 Agent。同会话串行执行 |
| 管理员手动处理 | 可补跑或忽略。保存渠道时选择清空忽略，绑定变更和忽略操作在同一事务生效 |
| 进程重启 | 中断的收件箱消息（`QUEUED`、`PROCESSING`）标为 `FAILED`。工具可能已经执行，禁止自动重放 |

积压限额与[会话执行队列](design/agent-runtime.md#会话与上下文)分别计算。运行成功后仍可能[发送失败](design/channel-feishu.md#发送失败与排查)。

## 待决策事项

### 飞书换绑后的历史会话

**当前换绑不会重置飞书会话。** 同一用户先私聊 Agent A，渠道改绑到 B 后继续私聊，B 可能读到 A 的对话和工具结果。同一群聊也会沿用历史。

[飞书会话键](../backend/src/main/java/com/agentfoundry/channel/ChannelInboxService.java)不含 Agent ID。[会话调度器](../backend/src/main/java/com/agentfoundry/session/SessionDispatcher.java)仅对 Playground 校验 Agent 归属，[历史查询](../backend/src/main/resources/mapper/ChatMessageMapper.xml)按会话 ID 读取。

- **临时建议**　职责或数据权限不同的 Agent 使用独立渠道。换绑前核对有效积压，默认补跑会交给新 Agent。忽略积压无法清除历史。
- **待决定**　换绑时新建会话、按 Agent 保留历史，还是允许管理员选择沿用历史。还需明确换回原 Agent 时的行为、存量会话和在途消息的处理方式。
