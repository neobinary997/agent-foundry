# OpsPilot · 智能运维排障助手

> 订单服务最近十分钟变慢了。是数据库连接不够、SQL 变慢，还是下游服务响应慢？

OpsPilot 计划在一个可重复制造故障的 Java 订单系统里，让 AI Agent 自己选择检查项，核对指标与日志，给出带证据的判断。即使无法确定原因，也要告诉使用者下一步查什么。

**当前阶段：方案设计完成，尚无可运行版本。** 第一项工作是 [复现连接池耗尽](https://github.com/neobinary997/OpsPilot/issues/1)。

[查看未完成任务](https://github.com/neobinary997/OpsPilot/issues?q=is%3Aissue%20is%3Aopen%20sort%3Acreated-asc) · [查看已完成任务](https://github.com/neobinary997/OpsPilot/issues?q=is%3Aissue%20is%3Aclosed) · [技术设计与流程图](docs/architecture.md) · [评测方案](docs/evaluation.md)

## 最终用起来是什么样

**[跟着值班工程师走一遍：订单详情变慢，要不要扩连接池？](docs/product-story.md)**

计划交付一个网页诊断工具。用户选服务和时间窗，用一句话描述告警，随后能看到助手查了哪些指标和日志。点击结论旁的证据编号即可核对原始信号，最后导出一份脱敏 Markdown 报告给接班同事。

验收时用同一句提问回放不同数据。连接池持续满载且有等待时，助手应指出请求卡在哪里。拿掉关键证据后，它应说明还缺什么。若证据指向下游调用，它应改变排查方向。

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
