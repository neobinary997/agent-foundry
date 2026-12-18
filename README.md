# OpsPilot · 智能运维排障助手

> 订单服务最近十分钟变慢了。是数据库连接不够、SQL 变慢，还是下游服务响应慢？

OpsPilot 计划在一个可重复制造故障的 Java 订单系统里，让 AI Agent 自己选择检查项，核对指标与日志，给出带证据的判断。即使无法确定原因，也要告诉使用者下一步查什么。

**当前阶段：方案设计完成，尚无可运行版本。** 第一项工作是 [复现连接池耗尽](https://github.com/neobinary997/OpsPilot/issues/1)。

[查看未完成任务](https://github.com/neobinary997/OpsPilot/issues?q=is%3Aissue%20is%3Aopen%20sort%3Acreated-asc) · [查看已完成任务](https://github.com/neobinary997/OpsPilot/issues?q=is%3Aissue%20is%3Aclosed) · [技术设计与流程图](docs/architecture.md) · [评测方案](docs/evaluation.md)

## 最终用起来是什么样

**[跟着值班工程师走一遍：订单详情变慢，要不要扩连接池？](docs/product-story.md)**

| 使用场景 | 如何使用 | 交付顺序 |
| --- | --- | --- |
| 在电脑前查问题 | 进入 [Web 工作台](https://github.com/neobinary997/OpsPilot/issues/7)，选择服务和时间窗，查看趋势、复核证据、追问和导出报告 | P0 |
| 手机上收到同事反馈 | 在群里 @ [飞书机器人](https://github.com/neobinary997/OpsPilot/issues/8)，在卡片上继续追问，点开网页查看同一份报告 | P1 |
| 还没人发现问题 | [主动告警](https://github.com/neobinary997/OpsPilot/issues/9) 触发只读诊断，飞书推送摘要，值班人员接手，恢复后保留记录 | P2 |

三个入口共用同一套诊断服务。网页和飞书之间切换时保留诊断编号、时间窗和追问记录。主动告警只触发排查，不自动修改系统。

验收时用同一句提问回放不同数据。连接池持续满载且有等待时，助手应指出请求卡在哪里。拿掉关键证据后，它应说明还缺什么。若证据指向下游调用，它应改变排查方向。

## 开发路线图

原有核心诊断计划估算 4～6 周。先跑通 01、02，随后完成 P0 工作台，再接入 P1 飞书与 P2 告警。新增联调时间单独评估。03～05 按依赖推进，06 负责最终联合验收。

| 阶段 | GitHub 任务 | 完成标志 |
| --- | --- | --- |
| 01 | [复现故障](https://github.com/neobinary997/OpsPilot/issues/1) | 能对比正常、故障、恢复三个时间窗 |
| 02 | [只读工具与 Agent](https://github.com/neobinary997/OpsPilot/issues/2) | 能生成带证据的报告，缺数据时说明原因 |
| P0 | [Web 工作台](https://github.com/neobinary997/OpsPilot/issues/7) | 可从历史会话复核和导出报告 |
| P1 | [飞书机器人](https://github.com/neobinary997/OpsPilot/issues/8) | 群聊提问、卡片追问、网页接续 |
| P2 | [主动告警](https://github.com/neobinary997/OpsPilot/issues/9) | 无人提问也能主动诊断、通知并跟踪恢复 |
| 03 | [故障案例检索](https://github.com/neobinary997/OpsPilot/issues/3) | 可切换检索并检查引用，能识别相似反例 |
| 04 | [调用限制与模拟审批](https://github.com/neobinary997/OpsPilot/issues/4) | 超时能停止，重复审批不产生重复动作 |
| 05 | [对照评测](https://github.com/neobinary997/OpsPilot/issues/5) | 五类样本、三种方案，逐例保留结果和误判分析 |
| 06 | [演示与复现](https://github.com/neobinary997/OpsPilot/issues/6) | 三条使用路径通过验收，网页可看报告和截图，新环境可复现 |

## 换设备后如何接着做

1. 从上方未完成任务进入，按阶段查看验收清单和最新评论。
2. 暂停前在对应 Issue 留下已验证结果、关联提交、阻塞点和下一个具体动作。长期有效的设计决定同步写进仓库文档。
3. 验收通过后附复现步骤或脱敏截图，再关闭 Issue。进度以 Issues 为准。

仓库只保留合成数据和脱敏实验记录。首版不接生产系统，不执行真实重启或配置变更。
