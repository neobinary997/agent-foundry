# 飞书接入与送达

## 应用配置

启用机器人和 WebSocket 长连接，订阅 `im.message.receive_v1`。后端须能访问飞书，无需公网回调地址。

| 能力 | 飞书权限 |
| --- | --- |
| 接收和发送消息 | `im:message`、`im:message:send_as_bot` |
| 私聊、群聊 @ | `im:message.p2p_msg:readonly`、`im:message.group_at_msg:readonly` |
| CardKit 流式卡片 | `cardkit:card:write` |
| 发言人姓名（可选） | `contact:user.base:readonly`，无权限或查询超时时使用简写 ID |

开发联调可临时设置 `--channel.receive-only=true`。它影响该进程的全部渠道，新消息去重后记为 `IGNORED`，不查姓名、不回复、不执行或补跑。移除参数重启后，测试消息仍不会补发。

## 连接与入站

- [渠道生命周期](../../src/main/java/com/agentfoundry/channel/ChannelLifecycleManager.java)按渠道串行处理配置和回调，握手独立执行。换连接后丢弃旧回调，但已发出的请求无法撤回。
- SDK 回调只做[解析过滤](../../src/main/java/com/agentfoundry/channel/feishu/FeishuMessageMapper.java)和异步投递，返回后即可 ACK。同一连接的待处理消息达到上限时，回调等待空位，状态变更不占消息名额。持续过载可能推迟 ACK，使用外部消息 ID 去重。**ACK 不保证落库**，此时若进程退出，尚未写入收件箱的消息可能丢失。
- [收件箱](../../src/main/java/com/agentfoundry/channel/ChannelInboxService.java)按渠道和外部消息 ID 去重，插入成功时直接返回记录，[补跑](../business-rules.md#积压与补跑)时按 ID 分批读取，条件更新避免重复认领。换绑时核对[历史归属](../business-rules.md#飞书换绑后的历史会话)。
- 用户私聊或群聊 @ 当前机器人时，非文本消息去重后记为 `IGNORED`，正常模式下排队发送仅支持文本的提示。无法解析的文本或移除机器人 @ 后为空的文本直接丢弃，不进收件箱。
- 通知、正式回复和 Agent 运行使用各自独立的 [KeyedSerialExecutor](../../src/main/java/com/agentfoundry/common/concurrent/KeyedSerialExecutor.java) 实例，渠道队列与会话执行队列物理隔离，避免回复任务占用执行队列并等待自身。过期提示应跳过。回复任务可并行创建私有卡片和查询姓名。发送前再次核对连接，换代时只关闭已创建的卡片，不发送消息或降级文本。
- 渠道层通过 [MessageDispatcher](../../src/main/java/com/agentfoundry/session/MessageDispatcher.java) 投递 `InboundMessage.ChannelInbound`，不拼装执行会话键，也不依赖 `session` 内部调度实现；管理端收件箱查询由 [ChannelAdminService](../../src/main/java/com/agentfoundry/channel/ChannelAdminService.java) 负责。

## 发送失败与排查

[ChannelEventBridge](../../src/main/java/com/agentfoundry/channel/ChannelEventBridge.java) 统一将 [AgentEvent](../../src/main/java/com/agentfoundry/runtime/AgentEvent.java) 翻译为面向渠道的 [StreamingReplySink](../../src/main/java/com/agentfoundry/channel/StreamingReplySink.java) 回调：只转发安全工具短名、正文增量和按 [RunFailureCode](../../src/main/java/com/agentfoundry/runtime/RunFailureCode.java) 映射的对外失败提示，拦截思考、参数与工具结果。[流式卡片](../../src/main/java/com/agentfoundry/channel/feishu/FeishuStreamingCardSink.java)仅依赖 `channel` 契约，专注合并增量、工具进度展示与降级发送。

| 现象 | 判断与处理 |
| --- | --- |
| 连接失败进入 `ERROR` | 检查应用凭据、网络和事件订阅，确认没有其他实例连接相同机器人。排除故障后在渠道列表点击「重连」 |
| 引用回复被明确拒绝 | 可改发到原会话。发送结果不确定时禁止换路径重发 |
| 卡片创建失败、发送明确失败或更新失败 | 等待运行结束，尝试降级为普通文本。关流失败单独记录，不因此重发正文 |
| Run 成功但收件箱失败 | 先核对 `status_reason` 和实际送达情况。模型或工具可能已执行，勿直接重跑 |
| 文本降级成功 | 运行也成功时收件箱记为 `COMPLETED`，仍保留降级说明。排障记录只保留必要说明与数字错误码 |

验证入口见[渠道与飞书测试](../../src/test/java/com/agentfoundry/channel/)。
