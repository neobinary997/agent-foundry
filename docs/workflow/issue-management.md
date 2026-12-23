# Issue 管理

## 权威来源

[Issue](https://github.com/neobinary997/agent-foundry/issues) 记录需求、验收标准、负责人和交接。[Milestone](https://github.com/neobinary997/agent-foundry/milestones) 确定迭代范围，[Project](https://github.com/users/neobinary997/projects/1/views/1) 展示状态，关联 PR 记录实现与评审。仓库维护长期有效的知识，进度只在 GitHub 维护。由维护者或已获授权的 Agent 更新，无需新增 Actions。

只选用开放且描述含「当前迭代」的 Milestone，且只能有一个。缺失或存在多个时先核实，不自行猜测版本。看板不可用时，通过 Issue、负责人、认领评论及关联 PR 核实进度，无法核实时记录不确定性，不编造状态。

### 切换迭代

维护者确认范围后，把「当前迭代」标记移至新 Milestone。手动将选定的 Epic 和任务加入项目，依次保存两个视图的筛选条件，将下表中的 `<版本>` 替换为实际里程碑名。版本规划保留所有里程碑，便于跨版本查阅。

| 视图 | 配置 |
| --- | --- |
| 迭代看板 | 按 Status 分列，筛选 `milestone:<版本>` |
| 待开发任务 | 筛选 `milestone:<版本> status:Ready is:open -label:epic no:assignee`，认领时再查依赖和执行方式 |
| 版本规划 | 按 Milestone 分组，关闭 Show hierarchy，平铺父子任务 |

保存后刷新视图，核对卡片数与里程碑范围。看板使用 Project 的 Status 字段，Issue 的开关状态和同名标签不能替代该字段。

## 结构与依赖

1. 查重并选择[功能建议](../../.github/ISSUE_TEMPLATE/feature_request.md)或[缺陷报告](../../.github/ISSUE_TEMPLATE/bug_report.md)。明确范围后，小任务可直接完善原 Issue。多项交付用 [Epic](../../.github/ISSUE_TEMPLATE/epic.md) 汇总目标，通过 Sub-issues 关联可独立验收的[任务](../../.github/ISSUE_TEMPLATE/task.md)。
2. 每项任务在 GitHub 的 Blocked by 中选择直接前置。父子层级只表示范围。确认无环、依赖方向正确、没有重复的传递依赖。正文中的编号用于说明，冲突时核对原生关系和决定依据。
3. 将 Epic 和子任务分别加入同一 Milestone 与 Project。选一个优先级，可选多个领域。验收标准具体、输入充分后再标记执行方式。核对卡片数、前置关系、首批 Ready 和整体验收任务。
4. 依赖关闭后核实其已完成并通过验收，取消或不再处理的 Issue 不视为满足依赖。变更范围时同步调整关联关系和验收标准。新增依赖或前置重新打开时，重新评估下游。

## 状态与标签

Project 使用以下状态。

| 状态 | 含义 |
| --- | --- |
| Backlog | 尚未就绪、等待普通依赖或汇总用 Epic |
| Ready | 已满足领取条件 |
| In Progress | 已认领，正在开发 |
| In Review | PR 已提交评审 |
| Blocked | 出现意外阻塞，需要记录原因和解除条件 |
| Done | 已完成验收 |

用 `needs-triage` 标记待分流，`needs-info` 标记信息不足，`ready-for-human` 标记需要人工处理。`ready-for-agent` 表示描述和验收标准足够执行，依赖仍须单独核实。用 `epic`、`task`、`bug`、`enhancement`、`documentation`、`research` 标记类型，用 `area:backend`、`area:frontend`、`area:database`、`area:infra` 标记领域。

## 选择与认领

1. 从当前 Milestone 的开放 Issue 开始，排除 Epic、待分流、缺信息或需人工处理的条目。Agent 只选带 `ready-for-agent` 的任务。核实全部前置、阻塞、负责人、有效认领及活跃 PR，含草稿 PR。认领前核对同一模块、迁移编号和公共接口是否存在并行冲突。
2. 依赖满足且无人认领的任务进入 Ready。普通等待留在 Backlog。若[待开发任务](https://github.com/users/neobinary997/projects/1/views/2)与原生依赖不一致，先查清原因并在授权范围内纠正。没有候选时汇报卡点，不越过依赖。
3. 按 `priority:high`、`priority:medium`、`priority:low` 顺序选择。同优先级先比较完成该项后可立即开工的直接后续任务数，再按 Issue 编号从小到大排序。缺少优先级时先分流。

认领前刷新 Issue、负责人、评论和关联 PR。设置负责人并在 Issue 评论中写明执行者标识、分支和本次范围。共用 GitHub 账号时结合评论和分支区分会话。写入后重新读取并核实归属，再转 In Progress。发现同时认领时先暂停该项，协调归属，保留对方变更。

## 交接与状态更新

交接前按[开发协作](development.md#交接与继续)记录交付信息，确认接手者后更新负责人和认领评论。意外阻塞时转 Blocked，记录原因、解除条件和需要谁决定。解除后重新核实依赖。正式提交评审时转 In Review，草稿 PR 保持 In Progress。PR 合并并验收后核对关闭结果，更新 Done，重新检查直接后续任务的依赖。没有代码的调研任务在结论获验收后关闭。

## 迭代汇报

按[版本规划](https://github.com/users/neobinary997/projects/1/views/3)核对范围，报告已验收任务数、范围内任务总数、在开发与评审的 PR、意外阻塞及下一项。排除汇总 Epic 和已取消任务，另列范围变动。关闭原因、验收结果或看板状态不一致时单列说明。Milestone 的原始百分比可能计入 Epic。
