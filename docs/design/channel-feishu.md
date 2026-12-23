# Channel SPI 与飞书接入详细设计

本模块将外部 IM 渠道与核心 Agent 引擎解耦，一期完整实现 **飞书（WebSocket 长连接 + CardKit 2.0 流式卡片）**，同时为后续接入企业微信、钉钉、Slack 保留统一扩展接口与能力降级机制。

---

## 1. 统一 Channel SPI 抽象

```java
public interface ChannelAdapter {
    String type();
    ChannelConnection open(ChannelCredentials credentials);
}
```

每次连接使用独立的 `ChannelConnection`。它通过 `start` 接收消息和连接状态回调，通过 `reply` 创建流式回复、`sendText` 发送提示，停用时执行 `close`。连接注册表按实例身份过滤旧连接回调。

### 出站抽象与能力降级设计
- 核心引擎只面向 `AgentEventListener` 输出流式事件，由渠道侧决定如何展示：
  - **支持流式更新的渠道**（如飞书 CardKit 2.0、后续钉钉 AI 卡片、Slack `chat.update`）：使用带节流的 `StreamingReplySink` 原地刷新卡片。
  - **不支持原地更新的渠道**（如企业微信普通自建应用）：自动退化为 `BufferedReplySink`，先发一条“正在处理中”，等待 `RunCompleted` / `RunFailed` 后发送最终完整消息。

---

## 2. 飞书接入设计（一期实现）

### 2.1 连接方式：WebSocket 长连接
- 采用飞书官方 `oapi-sdk` 的长连接客户端（`com.lark.oapi.ws.Client`），订阅 `im.message.receive_v1` 事件。
- **优势**：单机内网部署无需申请公网域名、无需配置 HTTPS 回调与加解密验签，直接出网连飞书即可。
- **动态热管理**：
  - 应用启动时，扫描 `channel` 表中 `type = FEISHU AND enabled = 1` 的记录，逐一在独立虚拟线程中启动长连接并更新 `runtime_status`。
  - 管理员在 Web 后台新增、修改凭据、启用或禁用某个飞书渠道时，通过 `ChannelLifecycleManager` 实时执行 `stop` / `start` 热切换，无需重启应用。
  - 配置提交后，每个渠道独立串行处理变更和回调。启动握手在单独的虚拟线程上进行，首次连接超过 45 秒会关闭并标记为 `ERROR`。凭据留空保留原值，管理接口只返回脱敏摘要。
  - 开发联调可临时用 `--agentfoundry.channel.receive-only=true` 启动。该进程的所有渠道只接收入站事件，消息去重后标记为 `IGNORED`，原因记录「仅接收测试」，不查询姓名、不回复、不触发 Agent 或补跑。移除该参数重启即可恢复普通模式，测试消息不会被补跑。

### 2.2 飞书应用必需权限清单
- `im:message` / `im:message:send_as_bot`（接收与发送消息）
- `im:message.p2p_msg:readonly`（接收私聊消息）
- `im:message.group_at_msg:readonly`（接收群聊 `@机器人` 消息）
- `cardkit:card:write`（创建与流式更新 CardKit 2.0 卡片）
- `contact:user.base:readonly`（可选，私聊和群聊的发言人姓名在本地缓存 5 分钟，最多 256 条。查询超时或无权限时显示简写 ID，详情保留完整 ID。）

### 2.3 入站消息解析与触发规则
1. **忽略自身与非支持消息**：过滤非用户发送的消息；对于一期暂不支持的纯图片/音频/文件消息，回复友好提示“当前暂仅支持文本消息”。
2. **私聊（`chat_type == "p2p"`）**：直接受理，构造 `session_key = "{channelId}:DM:{senderOpenId}"`。
3. **群聊（`chat_type == "group"`）**：
   - 检查事件中的 `mentions` 列表是否包含当前机器人（通过启动时获取并缓存的机器人 `bot_open_id` 精准匹配，避免误判 `@其他同事`）。
   - **未 `@机器人`**：直接丢弃返回 ACK。
   - **已 `@机器人`**：剥离文本中的 `@_user_x` 占位符，解析发言人姓名（带 Caffeine / 内存缓存），构造 `session_key = "{channelId}:GROUP:{chatId}"`。
4. **立即 ACK、写收件箱与解耦路由**：
   - WebSocket 回调方法内仅做基础解析、立即返回 ACK，将消息交由虚拟线程处理，绝不阻塞飞书 SDK 回调线程。
   - **入站收件箱（`channel_inbound_message`）落库与幂等**：尝试插入收件箱记录，由 `(channelId, externalMessageId)` 唯一索引完成强幂等去重；重复事件直接静默丢弃。
   - 只有入库、状态认领和提交任务需要在渠道锁内执行。姓名查询、排队通知、卡片发送与收尾都在锁外的虚拟线程执行。通知和正式回复分别使用 `notice:`、`reply:` 加会话键排队，避免与 Agent 运行队列互相等待。通知结果按原状态写回，不能覆盖已补处理或已忽略的消息。
   - 通知出队时重新核对收件箱状态，跳过已变更的记录。正式回复在查询姓名前后检查连接，若连接已替换，记录为 `FAILED` 并停止投递。已发往飞书的请求无法撤回。
   - **判断目标 Agent 状态**：
     - 若渠道尚未绑定 Agent，或绑定的 Agent 处于 `DISABLED` 状态：
       - 检查该 `session_key` 下 24 小时内处于 `PENDING_AGENT` 的消息数；
       - 未达 10 条上限 → 落为 `PENDING_AGENT`，通过飞书 `reply` 接口向原消息回复友好提示（告知暂未接入可用 Agent，任务已登记排队，接入/恢复后自动处理）；
       - 已达 10 条上限 → 落为 `IGNORED`（`status_reason = PENDING_LIMIT_EXCEEDED`），回复提示“当前待处理消息已达上限（10 条），请等待管理员接入/恢复 Agent 后再试”。
     - 若渠道已绑定且 Agent 为 `ENABLED`：更新状态为 `QUEUED`，投递至 `SessionDispatcher` 执行。

### 2.4 绑定 / 重新启用 Agent 后的积压补跑（`ChannelInboxService.replay`）
- 触发时机：
  1. 管理员在 Web 后台为某 `channel` 绑定/更换一个已启用的 Agent；
  2. 管理员将某处于 `DISABLED` 状态的 `agent` 重新切换为 `ENABLED`（遍历其所有已启用的关联渠道）。
- 执行步骤：
  1. 先将目标渠道下 `status = PENDING_AGENT` 且 `received_at < NOW() - 24h` 的消息批量更新为 `EXPIRED`。
  2. 若管理员选择「清空忽略」，将剩余 `PENDING_AGENT` 批量更新为 `IGNORED`；若选择「立即补处理（默认）」，按 `id ASC` 查询剩余 `PENDING_AGENT` 消息，采用乐观状态流转（`UPDATE ... SET status='QUEUED', bound_agent_id=? WHERE id=? AND status='PENDING_AGENT'` 防止并发重复补跑），逐条投递到对应 `SessionDispatcher` 串行队列执行。
  3. 补跑执行期间，流式卡片同样通过原 `external_message_id` 引用回复（若原消息已被撤回/失效导致 `reply` 报错，自动降级为直接发送到 `external_chat_id`）。

---

## 3. 飞书 CardKit 2.0 流式卡片生命周期与节流

飞书流式卡片严格遵循 **4 步生命周期**：

```text
Step 1: 创建卡片实体 (POST /cardkit/v1/cards, spec_version=2.0, streaming_mode=true)
        初始元素含 1 个 markdown 组件 (element_id="main_md", content="⏳ 已收到，正在思考...")
          ↓
Step 2: 以 interactive 类型发送该 card_id 到目标会话 (优先 reply 原消息，群聊体验更清晰)
          ↓
Step 3: 消费 AgentEvent 期间节流刷新 (PUT /cardkit/v1/cards/:card_id/elements/main_md/content)
        - 传入全量累积内容 + 递增 sequence/独立 uuid
        - 节流间隔: 400ms (远低于飞书 10次/秒 的硬上限)
        - 文本组装示例:
          * 工具执行中: 在顶部或折叠区显示状态行，如 "🔧 正在调用工具：`query_orders`..."
          * 正文生成中: 持续追加正文增量
          ↓
Step 4: 收尾关闭 (finally 块保证必执行)
        - 刷入最后一次完整文本（避免节流窗口丢失末尾字符）
        - 调用 PATCH /cardkit/v1/cards/:card_id/settings 关闭 streaming_mode=false
```

### 关键防坑点
1. **单卡片刷新频控**：每 **400ms** 最多发一次 `PUT`。合并高频增量时保留最近的工具进度，即使模型已完成也先展示进度，再刷新最终正文。工具名只取展示名中最后一个 ` / ` 后的安全标识，不显示参数、结果或推理内容。
2. **必关流式状态**：无论任务成功、超时、达到 `max_steps` 还是内部异常，必须在 `finally` 中调用 `PATCH` 将 `streaming_mode` 设为 `false`，否则卡片会卡在加载动画状态长达 10 分钟直到飞书服务端强制超时。
3. **卡片创建失败降级**：若 `cardkit` 权限未开通或接口异常导致流式卡片创建失败，自动记录告警日志并降级为普通文本消息发送最终回复，确保核心业务不中断。
4. **群聊引用回复**：在群聊中优先使用飞书 `reply` 接口回复触发消息的 `message_id`，让群成员一眼看出机器人是在回复哪一条提问。
5. **发送记录**：使用现有 `status_reason` 保存发送方式、卡片更新次数、工具进度刷新次数、降级阶段和关流结果。只保留数字错误码，不保存飞书原始错误。若发送请求结果不确定，不切换到另一路径重发。历史记录不推测发送方式。
