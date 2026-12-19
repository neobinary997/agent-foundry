# 任务导航

新会话从[项目约定](../../AGENTS.md)和[术语表](../../GLOSSARY.md)开始。以下流程无需安装个人 Skills。

1. **确定任务。** 有编号时按[任务跟踪约定](issue-tracker.md)查看正文、父规格、评论和两种依赖。选任务时结合优先级、[分诊状态](triage-labels.md)和阻塞项。
2. **确认起点。** 用 `git status -sb` 和 `git log -5 --oneline` 核对分支、已有改动和近期实现。保留未提交工作。按下表查阅相关章节、决策和测试，跨模块任务合并相关行。
3. **实施与验证。** 把验收项对应到可观察行为。修复缺陷先复现，再写回归测试。先跑相关用例，再做[统一检查](../../AGENTS.md#python-工程规范)。记录未测范围，离线结果不能代替外部联调。
4. **交接。** 分开核对工作区、远端提交和验收证据。按授权范围提交、推送和更新 Issue。暂停时记录已验证结果、阻塞原因和下一步。

## 按任务选资料

后端路径相对 [opspilot/](../../apps/backend/src/opspilot/)，测试文件相对 [后端测试目录](../../apps/backend/tests/)。

| 任务 | 先读 | 代码入口 | 重点验证 |
|---|---|---|---|
| 产品行为、术语或新需求 | [领域文档](domain.md)、[产品故事](../product-story.md) | 当前入口和对应 Issue | 区分预期体验与现有行为 |
| 执行循环、预算、恢复 | [ADR 0001](../adr/0001-runtime.md)、[执行约定](../architecture.md#内嵌-runtime-的执行约定) | `runtime/loop.py`、`runtime/checkpoint.py` | `test_runtime.py`，接管后不重置预算 |
| 取证、SQL、连接池、裁决 | [ADR 0002](../adr/0002-evidence.md)、[证据规则](../architecture.md#规则校验与停止条件) | `agent/investigator.py`、`rules/pool.py`、`rules/sql.py` | `test_general_investigation.py`、`test_investigate.py`、`test_pool.py`、`test_sql.py`，含反例与缺失项 |
| 模型、报告、会话授权 | [报告生成](../architecture.md#报告生成)、[降级验收](../evaluation.md#降级与重试验收) | `models/openai.py`、`reports/render.py`、`api/sessions.py`、`api/reports.py` | `test_llm.py`、`test_report.py`、`test_sessions.py` |
| 告警、冷却与通知 | [诊断流程](../architecture.md#一次诊断怎么走)、[审查清单](../architecture.md#持久化改动审查清单) | `alerts/lifecycle.py`、`alerts/pipeline.py`、`notifications/dispatch.py` | `test_pipeline_faults.py`、`test_outbox.py`，涉及事务加跑 `postgres` |
| 调度、租约、数据库迁移 | [审查清单](../architecture.md#持久化改动审查清单)、[ADR 0001](../adr/0001-runtime.md) | `queue/scheduler.py`、`queue/worker.py`、`storage/`、`migrations/` | `test_queue.py`、`test_queue_worker.py` 和 `postgres`，另核对迁移路径 |
| Compose、首次体验、服务配置 | [ADR 0003](../adr/0003-deployment.md)、[快速启动](../../README.md#本地一键体验) | [Compose](../../compose.yaml)、`demo/application.py`，手动服务看 `main.py` 和 `bootstrap.py` | `test_demo.py`、`test_service.py`。冒烟脚本会重启本机项目，先确认运行环境 |
| 实验采集、回放、评分 | [技术对照](../evaluation.md#技术对照实验)、[盲测约定](../evaluation.md#盲测记录与评分约定v1) | [采集与回放](../../evals/runners/)、[评分](../../evals/scoring/) | [评测测试](../../evals/tests/)。正式样本只用于验收，答案只供独立复核和评分 |

## 示例：接手批量回放

读取 [#28](https://github.com/neobinary997/OpsPilot/issues/28) 和父规格 [#5](https://github.com/neobinary997/OpsPilot/issues/5)，核对 #26 和 #27 的交付证据。对照[单样本入口](../../evals/runners/comparison.py)与[评分契约](../../evals/scoring/contracts.py)，用合成输入验证断点续跑和失败计数。换机后若没有冻结批次，仍可开发离线模式，正式验收须另行取得授权与批次。
