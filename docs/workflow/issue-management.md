# Issue 管理

## 权威来源

[Issue](https://github.com/neobinary997/agent-foundry/issues) 记录需求、验收标准、负责人和交接。[Milestone](https://github.com/neobinary997/agent-foundry/milestones) 确定迭代范围，[Project](https://github.com/users/neobinary997/projects/1/views/1) 展示状态，关联 PR 记录实现与评审。仓库维护长期有效的知识，进度只在 GitHub 维护。由维护者或已获授权的 Agent 更新，无需新增 Actions。

自动选任务和汇报迭代时，只用唯一一个描述含「当前迭代」的开放 Milestone。缺失或存在多个时先核实，不自行猜测版本。用户已指定具体任务时，无需先盘点整个迭代。看板不可用时，通过 Issue、负责人和关联 PR 核实进度，说明未同步项，继续能确认归属的工作。

### 切换迭代

维护者确认范围后，把「当前迭代」标记移至新 Milestone。手动将选定的 Epic 和任务加入项目，依次保存两个视图的筛选条件，将下表中的 `<版本>` 替换为实际里程碑名。版本规划保留所有里程碑，便于跨版本查阅。

| 视图 | 配置 |
| --- | --- |
| 迭代看板 | 按 Status 分列，筛选 `milestone:<版本>` |
| 待开发任务 | 筛选 `milestone:<版本> status:Ready is:open -label:epic no:assignee`，认领时再查依赖和执行方式 |
| 版本规划 | 按 Milestone 分组，关闭 Show hierarchy，平铺父子任务 |

保存后刷新视图，核对卡片数与里程碑范围。看板使用 Project 的 Status 字段，Issue 的开关状态和同名标签不能替代该字段。

## 结构与依赖

1. 按[拆分与认领](development.md#拆分与认领)决定是否建单。查重后优先完善原 Issue，写清目标和可观察的验收结果。按需使用[功能建议](../../.github/ISSUE_TEMPLATE/feature_request.md)或[缺陷报告](../../.github/ISSUE_TEMPLATE/bug_report.md)。
2. 多项独立交付需要汇总时才建 [Epic](../../.github/ISSUE_TEMPLATE/epic.md)，通过 Sub-issues 关联[任务](../../.github/ISSUE_TEMPLATE/task.md)。父子层级只表示范围。只把缺少后就无法继续的直接前置放入 Blocked by，建议顺序和协作关系写在正文。
3. 纳入迭代的任务加入对应 Milestone 和 Project，设置优先级与执行方式，领域标签按需添加。范围调整或前置重新打开时，只复核受影响的任务。前置须已完成并验收，取消或仅提交评审不算完成。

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

1. 用户指定任务时直接核对目标、前置和归属。自动选择时从当前迭代的[待开发任务](https://github.com/users/neobinary997/projects/1/views/2)开始，只选带 `ready-for-agent` 的开放任务，排除 Epic、待分流、缺信息和需人工处理的条目。
2. 按高、中、低优先级选择，同级优先推进核心流程或能解锁后续的任务，再按编号排序。批量开发可一次核对同一组任务，优先选能一起交付或彼此独立的工作。
3. 开始前检查直接依赖、负责人、有效认领和关联 PR（含草稿）。并行工作核对可能冲突的公共接口、迁移编号和文件。看板滞后时以实际依赖和认领情况为准。没有可做的任务时说明卡点。

获授权后设置负责人并转 In Progress。仅在多人共用账号、并行认领或归属不明时，补充执行者、分支和范围并复核。发现重复认领时只暂停冲突项，保留对方变更。

## 交接与状态更新

按开始开发、提交评审、验收完成三个节点更新，可批量同步。已有 PR 记录的内容无需再复制到 Issue。换人时按[交接与继续](development.md#交接与继续)补充上下文。

- 草稿 PR 保持 In Progress，正式提交后转 In Review。等待评审期间可继续已授权的独立任务。
- 等待普通前置留在 Backlog。意外阻塞才转 Blocked，记下原因和解除条件。
- 合并并逐项验收后，将已完成任务转 Done，复核直接后续任务，依赖满足且无人认领的转 Ready。调研任务在结论获验收后关闭。

## 迭代汇报

按[版本规划](https://github.com/users/neobinary997/projects/1/views/3)核对范围，报告已验收任务数、范围内任务总数、在开发与评审的 PR、意外阻塞及下一项。排除汇总 Epic 和已取消任务，另列范围变动。关闭原因、验收结果或看板状态不一致时单列说明。Milestone 的原始百分比可能计入 Epic。
