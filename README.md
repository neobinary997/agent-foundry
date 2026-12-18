# OpsPilot · 智能运维排障助手

> 订单服务最近十分钟变慢了。是数据库连接不够、SQL 变慢，还是下游服务响应慢？

OpsPilot 计划在一个可重复制造故障的 Java 订单系统里，让 AI Agent 自己选择检查项，核对指标与日志，给出带证据的判断。即使无法确定原因，也要告诉使用者下一步查什么。

**当前阶段：方案设计完成，尚无可运行版本。** 第一项工作是 [复现连接池耗尽](https://github.com/neobinary997/OpsPilot/issues/1)。

[查看未完成任务](https://github.com/neobinary997/OpsPilot/issues?q=is%3Aissue%20is%3Aopen%20sort%3Acreated-asc) · [查看已完成任务](https://github.com/neobinary997/OpsPilot/issues?q=is%3Aissue%20is%3Aclosed) · [技术设计与流程图](docs/architecture.md) · [评测方案](docs/evaluation.md)

## 第一版要交付什么

输入服务名、时间范围和问题，得到一份人能复核的诊断报告。首版只读查询模拟环境，优先跑通连接池耗尽这一个场景。第二个验收用例是拿走关键证据，观察助手能否明确保留判断。

### 预期报告示例

以下是演示文案，未使用实际运行数据。

| 项目 | 示例内容 |
| --- | --- |
| 现象 | 与前十分钟相比，订单查询 P99 明显上升，请求量基本稳定。[E1] |
| 初步判断 | 请求在等待数据库连接。连接池持续满载，等待数上涨，应用日志出现连接获取超时。[E2][E3] |
| 尚不能确定 | 连接为何长期被占用。慢查询和应用长事务都可能产生相似表现。 |
| 下一步 | 对齐 SQL 耗时和事务持有时长，检查哪个信号先变化。暂不建议直接扩大连接池。 |

E1 来自 HTTP 指标，E2 来自连接池指标，E3 来自脱敏应用日志。实际报告应能按编号回到具体时间窗和原始信号。

## 4～6 周开发计划

按个人业余开发估算。前两阶段构成最小可演示版本，时间有限时优先保留诊断回放和评测。

| 阶段 | GitHub 任务 | 完成标志 |
| --- | --- | --- |
| 01 | [复现故障](https://github.com/neobinary997/OpsPilot/issues/1) | 能对比正常、故障、恢复三个时间窗 |
| 02 | [只读工具与 Agent](https://github.com/neobinary997/OpsPilot/issues/2) | 能生成带证据的报告，缺数据时说明原因 |
| 03 | [故障案例检索](https://github.com/neobinary997/OpsPilot/issues/3) | 可切换检索并检查引用，能识别相似反例 |
| 04 | [调用限制与模拟审批](https://github.com/neobinary997/OpsPilot/issues/4) | 超时能停止，重复审批不产生重复动作 |
| 05 | [对照评测](https://github.com/neobinary997/OpsPilot/issues/5) | 五类样本、三种方案，逐例保留结果和误判分析 |
| 06 | [演示与复现](https://github.com/neobinary997/OpsPilot/issues/6) | 网页可看报告和截图，新环境可按文档复现 |

## 换设备后如何接着做

1. 从上方未完成任务进入，按阶段查看验收清单和最新评论。
2. 暂停前在对应 Issue 留下已验证结果、关联提交、阻塞点和下一个具体动作。长期有效的设计决定同步写进仓库文档。
3. 验收通过后附复现步骤或脱敏截图，再关闭 Issue。进度以 Issues 为准。

仓库只保留合成数据和脱敏实验记录。首版不接生产系统，不执行真实重启或配置变更。
