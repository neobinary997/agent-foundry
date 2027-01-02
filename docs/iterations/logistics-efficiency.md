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
