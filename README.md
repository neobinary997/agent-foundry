<h1 align="center">OpsPilot</h1>

<p align="center"><strong>服务出现异常，下一步查什么？</strong></p>
<p align="center">面向后端开发者的只读 AI SRE Agent。根据告警或开发者的问题，结合指标、日志和排查手册调查故障，给出可复核的排查建议。</p>

<p align="center">
  <img alt="开发阶段" src="https://img.shields.io/badge/阶段-开发中-475569?style=flat-square">
  <img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-2563EB?style=flat-square">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?style=flat-square">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-336791?style=flat-square">
</p>

<p align="center">
  <a href="#本地一键体验">快速启动</a> ·
  <a href="#离线回放">离线回放</a> ·
  <a href="docs/product-story.md">值班案例</a> ·
  <a href="#启动本机诊断服务">本机部署</a> ·
  <a href="#调查架构">调查架构</a> ·
  <a href="#开发路线图">路线图</a>
</p>

---

## 调查架构

[![OpsPilot 架构与实现状态。告警和手动请求进入队列，Agent 调用只读工具核查证据，输出授权报告和可选飞书通知。](docs/assets/opspilot-architecture.svg)](docs/assets/opspilot-architecture.svg)

图中标注的是代码实现范围。多轮调查已用模拟模型验证，真实模型和飞书需另行联调。查看[架构设计与执行流程](docs/architecture.md)。

- **告警触发**　命中策略的严重告警优先入队。普通告警默认等待 30 秒，合并同一服务的关联事件。原有值班通知独立发送。
- **只读取证**　对比基线窗与故障窗的指标，回查相关日志。默认执行固定检查，启用模型后可根据已有证据选择下一项检查。证据不足时，报告列出已查项、证据缺口和建议。
- **持续跟踪**　启用飞书后，诊断启动时发送「正在排查」卡片。告警恢复和诊断结果更新到原卡片，完整报告需授权访问。中断后可从检查点继续，沿用原预算。

> [!IMPORTANT]
> 当前面向本机开发和故障实验，尚未接入生产系统。OpsPilot 提供排查建议，不自动重启服务、修改配置或执行扩容。

## 本地一键体验

准备 Docker 和 Compose v2。默认只运行 Python API 和诊断数据库 PostgreSQL，凭据初始化容器执行一次后退出。首次构建需要联网，无需安装 Python、Java 或配置模型密钥。

```bash
git clone https://github.com/neobinary997/OpsPilot.git
cd OpsPilot
docker compose up -d
docker compose ps
curl -fsS http://localhost:18090/ready
```

容器启动后，等 `api` 显示 `healthy`，或就绪检查返回 `ready`，再打开 [本地首页](http://localhost:18090/)。首次打开会用开发快照执行离线固定检查。对比基线窗与故障窗，你会看到连接获取超时 38 次、等待峰值和下一步建议。这些证据能确认连接获取受阻，无法单独证明连接泄漏。

```bash
docker compose logs --tail 50 api queue-db  # 查看启动日志
docker compose down                         # 停止核心服务，保留报告与凭据
```

### 可选：启动模拟业务与监控

需要产生真实的开发流量时，启用 `demo`。它额外启动 Java orders、库存服务、订单数据库、Prometheus 和 Loki。首次构建会下载 JDK 和 Maven 依赖。两种模式共用诊断数据库，首页始终回放同一份开发快照。

```bash
docker compose --profile demo up -d
docker compose --profile demo ps
docker compose --profile demo exec -T api python - --lab < scripts/demo_smoke.py
```

直接执行默认的 `up` 不会停止已经运行的演示容器。只停模拟业务与监控可执行 `docker compose --profile demo stop orders inventory db prometheus loki`。停止整套服务并保留诊断数据用 `docker compose --profile demo down`。Grafana 和 Alertmanager 仍由单独的[实验环境](docs/evaluation.md#1-开发环境复现)和告警联调流程管理。

<details>
<summary>排错、验证在线实验链路与清理</summary>

- 端口 18090 被占用时，用 `docker ps` 查看端口映射，并检查是否运行了下方手动服务。确认原服务可以停止后释放端口。执行 `docker compose --profile demo down` 清除未完成端口绑定的容器，再运行 `docker compose up -d --build`。
- 数据库未就绪时，查看 `docker compose ps -a` 和上面的日志。`init-db-access` 正常完成后退出，`queue-db` 健康后才会启动 API 并自动迁移。修复原因后重跑启动命令，无需清空数据卷。
- 演示只发布本机 18090，首页仅展示固定示例。私有接口仍需认证。演示不读取手动服务的配置，不调用真实模型或飞书。需要接入真实开发数据或配置访问凭据时，先停止演示，再按[本机部署](#启动本机诊断服务)操作。
- 在仓库根目录执行 `sh scripts/demo-smoke.sh` 可验证就绪、报告、匿名访问限制及重启后的诊断编号。脚本会短暂停止本项目，依次启动核心服务、启用演示、重启回核心模式。期间向独立 orders 发送请求，核对 Prometheus 计数和 Loki 请求编号。成功后仅核心服务保持运行。
- **仅在确定不再保留演示数据时**使用 `docker compose --profile demo down -v`。它会删除演示卷中的数据库、报告和随机凭据，下次启动将重新初始化。

</details>

## 一次初诊

> **orders　·　连接获取受阻**
>
> **现场证据**　故障窗内，获取数据库连接超时 **38 次**。其中一条请求日志记录了 **305 ms** 的连接等待。
>
> **判断边界**　可以确认请求在等连接。仅凭这些记录，还不能断定存在连接泄漏，也无法判断扩容是否有效。
>
> **下一步**　对照同一时间窗的慢 SQL 和长事务，检查哪些请求拿到连接后迟迟没有归还。

以上是根据[开发快照](docs/evaluation.md#开发快照实测)整理的报告示例。下方命令可以复核这两条证据。

## 离线回放

准备 Python 3.12+ 和 uv，在仓库根目录运行。依赖安装完成后，回放无需 Docker、数据库或模型密钥。

```bash
uv sync --locked --package opspilot
uv run --locked --no-env-file --package opspilot python -m evals.runners.runtime
```

脚本先查连接池指标，发现超时后再查请求日志。输出中的 `facts` 和 `evidence_refs` 可逐项对应。

| 检查 | 观测值 | 证据编号 |
| --- | --- | --- |
| 故障窗内的连接获取超时总次数 | `timeouts=38` | `orders:2:pool` |
| 单条请求的连接等待时间 | `pool_wait_ms=305` | `orders:2:sample` |

这条回放使用脚本模拟模型决策与用量，输出包含 `simulated_usage: true`。完整的调查轮次和停止原因见 [Runtime 回放说明](docs/evaluation.md#14-离线执行回放)。

## 同样是请求变慢，排查方向有何不同？

下面三组数据取自 Java 订单服务第一轮故障注入。前两组都出现连接超时，SQL 耗时却相差很大。

| 实验场景 | 请求 P99 | 连接获取超时 | 值班时先查什么 |
| --- | ---: | ---: | --- |
| 查询后继续持有连接 | 1,222 ms | 38 次 | SQL 平均仅 0.65 ms，检查事务范围和归还连接前的操作 |
| 数据库内延迟 | 1,014 ms | 34 次 | SQL 平均约 703 ms，按指纹对比基线并核对慢查询日志 |
| 获取连接前下游超时 | 426 ms | 0 次 | 下游调用平均约 402 ms，沿请求编号核对超时发生的位置 |

[查看两轮实验的 900 次请求与复现步骤](docs/evaluation.md#1-开发环境复现) · [了解 SQL 性能退化的判定条件](docs/evaluation.md#sql-退化规则边界)

## 启动本机诊断服务

### 1. 准备实验环境

先启动 [orders 实验环境](docs/evaluation.md#1-开发环境复现) 和本机 PostgreSQL 开发库 `queue11_dev`。以下示例使用名为 `opspilot-queue-11-dev` 的数据库容器。

在仓库根目录执行以下命令。若已有配置文件，`cp -n` 会保留原文件。

```bash
uv sync --locked --package opspilot
docker port opspilot-queue-11-dev 5432
cp -n .env.example .env
```

按 [.env.example](.env.example) 填写本机配置。进程环境变量优先于根目录 `.env`，未设置时使用模板中的默认值。配置变更后重启。请勿提交凭据或将其放进报告链接。

<details>
<summary><strong>展开配置表 · 数据库、访问凭据、模型与飞书</strong></summary>

| 配置 | 用途 |
| --- | --- |
| `DATABASE_URL` | 必填。将模板中的端口替换为上一步查到的本机端口。仅支持 127.0.0.1 上的 queue11_dev。迁移命令创建缺失的 schema 和表。飞书开启使用 opspilot_dev，关闭使用 opspilot_local，两者的报告和队列独立保存。 |
| `ALERT_WEBHOOK_SECRET`、`REPORT_ACCESS_TOKEN` | 必填。分别使用独立的随机值，至少 32 位可见 ASCII 字符，不含空格。前者验证告警来源，后者授权诊断 API 和报告访问。 |
| `APP_BASE_URL` | 监听和报告链接共用的本机地址，默认 http://127.0.0.1:18090，仅可调整端口。 |
| `PROMETHEUS_URL`、`LOKI_URL` | 默认使用本机 19090、13100 端口。旁路告警实验可将 Prometheus 切换为 http://127.0.0.1:29090。 |
| `LLM_MODE` | 默认 offline，执行固定检查。切换为 openai 时必须填 `LLM_API_KEY`、`LLM_BASE_URL`（如 https://example.org/v1）和 `LLM_MODEL`。模型须支持 Chat Completions 工具调用及用量统计。仅本机可用 HTTP。单次请求超时 `LLM_TIMEOUT` 默认 30 秒，仍受诊断总预算限制。 |
| `FEISHU_ENABLED` | 默认 false，仅本地记录通知。开启需填 `FEISHU_APP_ID`、`FEISHU_APP_SECRET`。默认接收方可用 `FEISHU_CHAT_ID`，自定义接收方通过 `FEISHU_RECEIVERS` 映射到群。仅使用已授权、已添加机器人的开发测试群，应用须有发消息和更新卡片权限。 |

</details>

### 2. 初始化开发库

空开发库首次启动前，使用有建表权限的开发账号执行以下命令。服务启动时只检查 Alembic 版本。运行账号需要读写业务表、使用序列及读取版本表。

```bash
uv run --locked --no-env-file --package opspilot python -m opspilot.migrate
```

飞书启用与禁用分别对应 `opspilot_dev`、`opspilot_local`，需分别初始化。

<details>
<summary><strong>已有开发库升级前必读 · 备份、版本与回退限制</strong></summary>

已有库须单独批准。先停写、备份目标 schema 并在隔离副本恢复，记录诊断、报告、检查点和队列行数及剩余预算。版本 0001 接管符合基线的表，0002 增加索引。缺少 `format_version` 的旧 JSON 按 v1 解析，新记录显式写 v1。未知检查点须人工核对，禁止清除预算后重跑。升级后核对行数、历史报告引用和未完成任务预算，再恢复服务。失败保持停写，检查版本与表结构，禁止强行标记版本。仅 0002 回退到 0001 时，可在隔离演练中调用 `migrate(conn, "0001")` 移除索引。跨基线恢复使用升级前备份及匹配的旧程序。

版本 0003 将协调器快照拆成调查、告警、成员、待调度和待通知记录。仅在停写期间升级，核对事件唯一键、关联数量、未处理意图和历史报告后再切换。旧快照只用于核对，切换后不会同步更新。已有新写入时禁止直接降级，先停写、导出增量、恢复同版本备份并核对增量。历史记录默认保留，轮询只选取活动调查和待处理意图，清理策略另行审批。初期运行单套服务，同一诊断目标通过 PostgreSQL 事务锁串行关联告警。

版本 0004 为已有通知补齐投递调度记录。产生投递版本或尝试记录后，回退需恢复备份以保留投递历史。

</details>

### 3. 启动与验证

确认模型供应方可接收脱敏开发证据后再开启真实调用。每个开发库只运行一个服务进程。

```bash
uv run --locked --no-env-file --package opspilot python -m opspilot
# 在另一个终端检查服务及数据库
curl -fsS http://127.0.0.1:18090/ready
```

就绪检查不产生模型费用。验证完成后按 Ctrl+C 停止服务。

### 4. 查看第一份报告

1. 打开本机 [API 文档](http://127.0.0.1:18090/docs)，使用报告令牌作为 Bearer 凭据。
2. 调用 `POST /diagnoses`，填写 `service`（`orders`）、唯一的 `request_id`、`event_id` 和 `pair`。在 `pair` 的 `baseline` 和 `incident` 中分别填写 `start`、`end`。时间戳需带时区，实时采集仅接受窗口边界。两个时间窗须相邻、等长，且各不超过一小时。
3. 用返回的 `diagnosis_id` 打开 `/reports/{diagnosis_id}`。浏览器用户名为 `developer`，密码为报告令牌。当前飞书报告链接仅能在运行服务的电脑上打开。

<details>
<summary><strong>可选 · 验证告警联调与飞书卡片更新</strong></summary>

在已有实验环境旁启动 [旁路 Alertmanager](lab/compose.alerting.yaml)。将 `ALERT_WEBHOOK_TOKEN_FILE` 指向仅含同一告警密钥、容器可读的本机文件，沿用 18090 端口。不要同时运行占用该端口的 active 演练脚本。

```bash
docker compose --env-file /dev/null -f lab/compose.alerting.yaml up -d --pull never --no-build
uv run python -c 'from lab.loadtest.replay import window; [window(mode, False, 12) for mode in ("normal", "hold", "recovery")]'
```

确认实验服务有订单流量，旁路 Prometheus 已完成抓取。核对 `POST /webhooks/alertmanager` 的 firing、enqueue、started、collect、report 和 recover 记录，确认测试群原卡片更新及授权报告可读。启用模型后，按诊断编号核对 `model_request` 和 `model_response` 日志。模型名以配置为准，工具执行轨迹见报告的 `trace`。报告出现降级提示或 trace 含 fallback 时单独计分。关闭旁路可用 `docker compose --env-file /dev/null -f lab/compose.alerting.yaml stop`。

</details>

## 扩展调查范围

手动发起 `POST /diagnoses` 时可附加 `question`，例如「为什么服务变慢了？」。开启模型后，问题和工具返回的脱敏摘要会发送给所配置的模型。问题和手册只填写可分享的开发信息。离线模式继续执行固定检查。`POST /diagnoses/{key}/questions` 仅保存追问，需要再次调查时使用 `POST /diagnoses/{key}/retry`。

将以下 JSON 作为 `CATALOG` 的示例配置。已有多个服务时，将可选的 `gauges`、`log_events`、`runbooks` 合并到对应条目，保留其他服务。示例要求该实例已上报指标和结构化事件。

```json
{
  "entries": [
    {
      "target": {"service": "orders", "environment": "dev", "instance": "orders-1"},
      "receiver": "orders-oncall",
      "gauges": ["jvm_pause_ms"],
      "log_events": ["gc_pause"],
      "runbooks": {"jvm": "比较两窗停顿峰值，再核对故障窗 GC 事件与慢请求时间。"}
    }
  ]
}
```

模型可以用 `query_gauge` 查询窗口峰值，用 `search_logs` 回查事件。授权报告单独展示带证据编号的待核实假设，群通知仅提示有线索。新增数据源通过 [工具注册表](apps/backend/src/opspilot/tools/registry.py) 接入。[离线示例](apps/backend/tests/test_general_investigation.py) 使用模拟决策验证完整流程。

## 技术栈与仓库布局

OpsPilot 采用模块化单体。FastAPI 接收告警与手动诊断请求，Worker 从 PostgreSQL 队列领取任务。内嵌 Agent Runtime 基于 asyncio 和 Pydantic，负责工具调用、预算控制及检查点恢复。

| 目录 | 内容 |
| --- | --- |
| [apps/backend/src/opspilot](apps/backend/src/opspilot/) | 启动入口与依赖组装，HTTP 路由在 `api/`，服务配置在 `config/` |
| [agent](apps/backend/src/opspilot/agent/) · [runtime](apps/backend/src/opspilot/runtime/) | 调查策略、执行预算与检查点恢复 |
| [models](apps/backend/src/opspilot/models/) · [tools](apps/backend/src/opspilot/tools/) · [knowledge](apps/backend/src/opspilot/knowledge/) | 模型适配、只读取证与排查手册 |
| [evidence](apps/backend/src/opspilot/evidence/) · [rules](apps/backend/src/opspilot/rules/) · [reports](apps/backend/src/opspilot/reports/) | 核对证据引用、裁决与报告展示 |
| [apps/backend/tests](apps/backend/tests/) | 行为测试、架构边界与并发恢复验证 |
| [lab](lab/) | Java 订单服务、模拟下游、故障注入和压测 |
| [evals](evals/) | 离线回放、评分与技术对照 |
| [infra](infra/) | Prometheus 与 Grafana 配置 |

[模块职责](docs/architecture.md#仓库与后端模块) · [开发检查](AGENTS.md#python-工程规范) · [领域术语](GLOSSARY.md)

## 开发路线图

优先级表示建议的开发顺序。具体开工条件看各 Issue 的前置依赖，分诊标签见[分诊约定](docs/agents/triage-labels.md)。已完成的工作和验收记录保留在[已关闭任务](https://github.com/neobinary997/OpsPilot/issues?q=is%3Aissue%20is%3Aclosed)中。

### P0 · 让 Agent 调查没有预设规则的故障

**从 [#58](https://github.com/neobinary997/OpsPilot/issues/58) 工具集注册与权限控制开始。** 现有版本支持按服务登记指标峰值、日志事件和排查手册。下一步让 Agent 发现可用信号、跨数据源补查，并根据反例调整调查方向。

| 任务 | 开工前置 | 验收重点 |
| --- | --- | --- |
| [#58](https://github.com/neobinary997/OpsPilot/issues/58) Toolset 注册与权限 | [#31](https://github.com/neobinary997/OpsPilot/issues/31)、[#49](https://github.com/neobinary997/OpsPilot/issues/49)、[#50](https://github.com/neobinary997/OpsPilot/issues/50) | 新增只读工具集无需改调查主循环 |
| [#59](https://github.com/neobinary997/OpsPilot/issues/59) Prometheus 指标发现 | [#58](https://github.com/neobinary997/OpsPilot/issues/58) | 按服务与时间窗查询受限时间序列 |
| [#60](https://github.com/neobinary997/OpsPilot/issues/60) Loki 日志检索 | [#58](https://github.com/neobinary997/OpsPilot/issues/58) | 按请求关联脱敏日志，控制返回量 |
| [#61](https://github.com/neobinary997/OpsPilot/issues/61) 自主调查与反例验证 | [#59](https://github.com/neobinary997/OpsPilot/issues/59)、[#60](https://github.com/neobinary997/OpsPilot/issues/60) | 根据新证据换方向，区分假设与确认结论 |
| [#62](https://github.com/neobinary997/OpsPilot/issues/62) 上下文与证据记忆 | [#61](https://github.com/neobinary997/OpsPilot/issues/61) | 裁剪后保留引用和反例，恢复沿用原预算 |
| [#63](https://github.com/neobinary997/OpsPilot/issues/63) 规则外故障开发实验 | [#62](https://github.com/neobinary997/OpsPilot/issues/62) | 复现 JVM 停顿、跨服务延迟、正常和缺证场景 |

### P1 · 扩展数据源、知识和交互

| 能力 | 任务与依赖 |
| --- | --- |
| 数据源与模型 | [#58](https://github.com/neobinary997/OpsPilot/issues/58) 完成后可并行接入 [#64](https://github.com/neobinary997/OpsPilot/issues/64) 外部 MCP、[#65](https://github.com/neobinary997/OpsPilot/issues/65) Kubernetes、[#67](https://github.com/neobinary997/OpsPilot/issues/67) 多模型适配。[#66](https://github.com/neobinary997/OpsPilot/issues/66) Tempo 链路追踪依赖 [#59](https://github.com/neobinary997/OpsPilot/issues/59) 和 [#60](https://github.com/neobinary997/OpsPilot/issues/60)。 |
| 知识与代码 | [#70](https://github.com/neobinary997/OpsPilot/issues/70) 排查手册与 [#71](https://github.com/neobinary997/OpsPilot/issues/71) 服务架构知识可并行，完成后由 [#3](https://github.com/neobinary997/OpsPilot/issues/3) 验证历史案例检索增益。[#15](https://github.com/neobinary997/OpsPilot/issues/15) 只读代码调查独立核对部署版本和执行证据。 |
| 调查体验 | [#61](https://github.com/neobinary997/OpsPilot/issues/61) 完成后交付 [#68](https://github.com/neobinary997/OpsPilot/issues/68) 基础 Web 调查页与执行轨迹。[#62](https://github.com/neobinary997/OpsPilot/issues/62) 完成后实现 [#72](https://github.com/neobinary997/OpsPilot/issues/72) 通用多轮会话，再由 [#8](https://github.com/neobinary997/OpsPilot/issues/8) 接入飞书。 |

### P2 · 验证调查质量与跨端体验

- **技术评测**　[#63](https://github.com/neobinary997/OpsPilot/issues/63) 完成后推进 [#5](https://github.com/neobinary997/OpsPilot/issues/5)，先做 [#28](https://github.com/neobinary997/OpsPilot/issues/28) 批量 A/B 回放与自动评分，再做 [#29](https://github.com/neobinary997/OpsPilot/issues/29) HTML 对照报告。[#26](https://github.com/neobinary997/OpsPilot/issues/26) 冻结的 30 例 orders 样本沿用 [#25](https://github.com/neobinary997/OpsPilot/issues/25) 评分口径，对比 [#27](https://github.com/neobinary997/OpsPilot/issues/27) 固定取证与 Agent，每组每例各跑 3 次。规则外故障使用独立评测集，分开报告引用有效性、错误归因、拒答和成本。开发用例不充当盲测样本，正式样本不得用于调试。
- **工作台**　[#69](https://github.com/neobinary997/OpsPilot/issues/69) 关联 Grafana 图表。[#7](https://github.com/neobinary997/OpsPilot/issues/7) 整合基础调查页、多轮会话、飞书与代码调查，再由 [#6](https://github.com/neobinary997/OpsPilot/issues/6) 联合验收告警、飞书和 Web 三种入口。
- **系统监控**　[#54](https://github.com/neobinary997/OpsPilot/issues/54) 验证 API、调度、Worker、模型、工具和通知链路自身的健康状态。

### P3 · 人员实验与企业试点

- [#30](https://github.com/neobinary997/OpsPilot/issues/30) 在 [#29](https://github.com/neobinary997/OpsPilot/issues/29) 后独立开展新手交叉实验。目标是首次找到正确排查方向的中位耗时降低至少 50%，准确率不下降。尚无人员实测结论。
- [#52](https://github.com/neobinary997/OpsPilot/issues/52) 统筹企业试点。[#53](https://github.com/neobinary997/OpsPilot/issues/53) 身份授权和 [#54](https://github.com/neobinary997/OpsPilot/issues/54) 监控就绪后，[#55](https://github.com/neobinary997/OpsPilot/issues/55) 演练独立部署与恢复。[#56](https://github.com/neobinary997/OpsPilot/issues/56) 结合 [#28](https://github.com/neobinary997/OpsPilot/issues/28)、[#29](https://github.com/neobinary997/OpsPilot/issues/29) 的结果评估容量与试点条件。仅限获授权的隔离环境。

[查看全部开放任务](https://github.com/neobinary997/OpsPilot/issues?q=is%3Aissue%20is%3Aopen) · [评测方案](docs/evaluation.md) · [代码级根因的证据要求](docs/architecture.md#l3-代码级根因分析)

## 换设备后如何接着做

从[任务导航](docs/agents/task-routing.md)找代码和测试入口。AI 协作规则见 [AGENTS.md](AGENTS.md)，长期设计取舍见[架构决策索引](docs/agents/domain.md#架构决策)。仓库不包含个人 Skills、历史对话或正式盲测数据。

1. 从[未完成任务](https://github.com/neobinary997/OpsPilot/issues?q=is%3Aissue%20is%3Aopen)进入，按阶段查看验收清单和最新评论。
2. 暂停前在对应 Issue 留下已验证结果、关联提交、阻塞点和下一个具体动作。长期有效的设计决定同步写进仓库文档。
3. 验收通过后附复现步骤或脱敏截图，再关闭 Issue。进度以 Issues 为准。

仓库只保留合成数据和脱敏实验记录。首版不接生产系统，不执行真实重启或配置变更。
