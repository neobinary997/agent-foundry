# 物流异常单变量试验

基于 04fb908 的[测量方法](logistics-baseline.md)和启用的 logistics-exception-triage v2。只交付离线候选，未在运行实例导入或换绑。按本轮目标，优先比较业务通过的模型尝试数、步数与累计输入，第三方单次时延只记录。

## 原始观察

| Run | 步 / 工具 | 输入 / 输出 | 缓存读 / 输入峰值 | 尝试 / 重试 | Run ms |
| --- | --- | --- | --- | --- | --- |
| 96 | 5 / 9 | 22078 / 3152 | 未知 | 未知 | 39336 |
| 98 | 9 / 9 | 43716 / 3113 | 22080 / 6269 | 9 / 0 | 53951 |

两条 Run 汇总均为 COMPLETED。Neo 记录同显式提示、空历史，96 的详情与历史各三次各成一组。复核时 96 已无 chat_message，无法重建执行区间。98 用基线目录的 `node scripts/run-metrics.mjs .run/logs/run-98.jsonl` 及[只读查询](../../scripts/logistics-history.sql)加 `-v sample=98` 核对。第 0 步显式加载，1 读 SOP，2 列表，3–8 依次为三笔各自的详情、客服，9 作答。九次均执行、无拦截或工具错误。第 0–8 步各一批各一个调用，批次墙钟依次为 11760、8493、153048、7634、7255、7776、10215、8066、7987 微秒。模型含准入合计 53612979 微秒。

98 绑定服务 8 未缩小白名单，运行前同步的列表、详情和客服三项缓存均为 readOnlyHint=true。[注册表](../../src/main/java/com/agentfoundry/mcp/ToolRegistry.java)经[装配](../../src/main/java/com/agentfoundry/assembly/ToolAssembler.java)传递标记。历史没有逐调用注册表快照或服务端区间。98 不跨步并行，96 同轮也不足以证明远端重叠。两条都未完成独立业务验收，差异只说明自然波动。

## A · #278

只在原第 3 条增加独立详情同轮、每批最多四个及依赖保序指引。SOP、其他指令和运行配置不动。假模型用同步门闩证明执行重叠、乱序完成与按 ID 顺序回填，另测写与未知屏障、上限、重复、超时、取消和白名单。模拟不能预测模型是否采用指引。

从技能管理导出原 v2 到本地忽略目录 .run/efficiency/v2.zip。[打包测试](../../src/test/java/com/agentfoundry/skill/LogisticsPackageTest.java)校验两个文件摘要，使用平台导出器和 MockMvc 导入接口，替换数据库映射器。输出同目录 logistics-exception-batcha.zip。

```sh
mvn -o -B -ntp -Dlogistics.v2=.run/efficiency/v2.zip -Dtest=LogisticsPackageTest,ToolExecutionCoordinatorTest,AgentRunnerTest,AgentRuntimeTest,McpSupportTest,ArchitectureBoundaryTest,DocumentationIntegrityTest test
node --test scripts/logistics-gate.test.mjs
```

第二条在有 v1 数据的基线目录运行，仅验证[验收器及合成反例](../../scripts/logistics-gate.md)。

## 手测与回退

1. 仅在隔离测试 Agent 复刻基线配置。技能管理导入 A，核对后启用，测试 Agent 只绑定该技能。新会话将原命令首词换为 `/logistics-exception-batcha`，余文逐字相同。同名导入会冲突，等长别名与新版本号仍可能影响分词。严格同名对照需在独立空实例分别导入原包和恢复原名及顶层目录名的候选。
2. 按[真实对照前置条件](logistics-baseline.md#真实对照前置条件)先确认预算和停止条件，再分空历史、相同历史前缀交错重复原版与候选。锁定授权、快照与模型，逐次保存脱敏测量与可信调用投影，补服务端时间线。核验完整分页、12 笔去重、3 笔异常、专属指标、证据、未知与冲突转人工。单列失败，记录输出、缓存、峰值、重试、批次和全程。按基线波动预登记阈值，门禁失败或未达改善即撤回。
3. A 回退时在测试 Agent 取消 A，恢复只绑定原 logistics-exception-triage v2，保存并核对，再停用专用 A。新建会话恢复原命令。原技能始终保留，同名 ZIP 不用于覆盖。

## B · #279

只从原 v2 取相同的元数据，替换[主指令](../../src/test/resources/logistics/instructions.md)和[参考 SOP](../../src/test/resources/logistics/exception-sop.md)，保留一次必读及续读路径，不含 A 调度指引。输出同目录 logistics-exception-briefb.zip。以下命令分别生成 A、B，均只读原包。

```sh
mvn -o -B -ntp -Dlogistics.v2=.run/efficiency/v2.zip '-Dtest=LogisticsPackageTest#batchDetails' test
mvn -o -B -ntp -Dlogistics.v2=.run/efficiency/v2.zip '-Dtest=LogisticsPackageTest#compactInstructions,McpSupportTest,SkillContextTest,ContextBudgetManagerTest,SessionLayerTest,AgentRuntimeTest,SessionDispatcherTest#playgroundMetrics,McpClientManagerFailureTest#routerValidatesJsonAndSchemaBeforeCallingRemoteServer' test
```

98 未压缩，按实际请求估算累计 29444。其中主指令 6867、schema 5274、SOP 5136、详情 3492、列表 3024、客服 911；其余为当前消息 2193、目录 1512、系统 927、框架 108。技能两项共 12003（40.8%），故先消除重复文字。实际供应商输入 43716，差额 14272 不外推。缓存读已包含在输入中，写入未知。

[假模型](../../src/test/java/com/agentfoundry/assembly/SkillRequestReplay.java)通过真实 SkillDirectory、SkillContext 和 AgentRuntime 取前两次请求中的完整工具消息，沿用 RunMetrics 的逐消息估算。第 1 次仅主指令，第 2–9 次含两项。其余来源逐步固定为 98 的估算值，未重建历史正文。以下均为未校准估算，不能换算实际节省或费用。

| 包 | 主指令 / SOP 单次 | 第 1 至 9 次请求估算 | 合计 |
| --- | --- | --- | --- |
| v2 | 763 / 642 | 1728、2412、2871、3201、3376、3711、3799、4107、4239 | 29444 |
| B | 444 / 334 | 1409、1785、2244、2574、2749、3084、3172、3480、3612 | 24109 |

B 固定轨迹差 5335（18.1%）。A 单次为 819 / 642，若仍走九轮会多 504，须观察是否真的减少往返。两者都不改变工具 schema、业务结果、权限、上下文预算或截断。

| 核查项 | B 保留位置和失败处理 |
| --- | --- |
| 快照与覆盖 | 主指令固定快照与筛选、列表和客服游标到 null、去重核对四项总数。完整空结果、未知单、失败、缺失和不完整分列。 |
| 分类与证据 | 主指令保留每笔详情、实际 ID 和来源。SOP 明确停滞严格超过 168h、引用停滞、阈值和超出时长三项原值，配送失败引用失败码与描述、核对地址争议双方。 |
| 安全与缺口 | 主指令限制只读和人工处置，未知、冲突转人工。资源缺失仅报已核事实和保守建议。回放验证资源不可用、解绑拒绝。通用回归另核对猜路径、非法参数、长文本续读、历史配对、摘要脱敏及紧预算下指令保留或明确失败。 |

B 手测从原版重新开始，仅绑定 B，命令首词换成 `/logistics-exception-briefb`，其余按上述两组规程。检查实际工具顺序、额外补查及证据是否完整。回退时解绑 B、恢复原 v2 并保存核对，停用专用 B，另开会话用原命令。两包均待 Neo 手测、小栖独立核验。离线门禁使用合成输入，不能证明候选模型回答正确。

### B 字段复核

原 B 混用了接口字段与验收输出字段，已在同名 ZIP 中修正。旧包作废，已导入旧 B 时只在隔离测试实例更新 B 的参考资源，核对版本后新开会话。原 v2 与 A 未改动。

本机仅调用已声明只读的列表和详情。用 Veyra MCP 的 tools/list 核对 readOnlyHint，再用 tools/call 调用 list_logistics_anomalies（空参数），按返回快照和命中 ID 调用 get_order_logistics_detail。将 MCP 文本解析为 JSON，与模拟 REST 的 GET /api/logistics/anomalies 和 GET /api/orders/{order_id}/logistics?snapshot_id={snapshot_id} 对照。列表及三笔详情分别深度相等，列表与详情的分类、快照、最新事件和专属字段一致。

- 停滞接口为 metrics.stale_hours、metrics.threshold_hours、metrics.exceeded_hours。仅在门禁报告将最后一项原值写入 over_threshold_hours，不重算。
- 配送失败的 details.failure_event_code、details.event_id 分别与 latest_event.event_code、latest_event.event_id 一致。字段缺失或不符须转人工。

回归在旧 SOP 上失败，修正后从假模型实收的资源消息验证上述映射。这里只核对字段与工具返回，未验证真实模型作答。
