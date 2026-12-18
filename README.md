# OpsPilot · 智能运维排障助手

> 订单服务最近十分钟变慢了。是数据库连接不够、SQL 变慢，还是下游服务响应慢？

OpsPilot 帮助缺乏排障经验的后端开发者回答第一个问题：“我该从哪里查起？”首版聚焦 Java 订单服务的三类故障，分别是连接池耗尽、慢 SQL 和下游调用超时。

## 首版产品定位

**命中策略的严重告警立即进入优先队列，普通告警默认聚合 30 秒后进入队列。** OpsPilot 根据告警识别服务、固定时间窗，将同一服务在相近时间内的关联告警合并为一次只读诊断，原有值班通知独立发送，无需等人发问。诊断启动时立即向飞书群发送「正在排查」卡片，完成后在原卡片展示脱敏摘要和只读 Web 报告链接。Agent 自动读取开发环境中实际采集的指标和日志，根据每一步的证据决定下一步查什么。即使固定规则能覆盖常见故障，首版仍保留动态选择检查项的能力，以便在证据变化时调整排查方向。

一次初诊的终点是**定位请求卡在哪里，解释判断依据，给出下一步检查建议**。例如，连接池满载且请求持续等待，说明获取连接受阻。报告要解释为什么需要看等待情况，建议检查慢 SQL 和长事务，避免仅凭满载就断言连接泄漏或建议扩池。新手可以在处理故障时学会如何判断，无需先查明最终根因。

证据不足时，报告必须拒绝归因，列出已排查项、缺少的证据和下一步建议。范围外的故障也不能硬套进三类已知场景。

**首版目标**是让新手找到正确排查方向的中位耗时比自行查看监控和日志降低至少 50%，同时准确率不下降。[评测方案](docs/evaluation.md)区分产品验收和技术对照实验，当前尚无实测结果。

**故障实验环境已通过两轮回放，诊断产品仍在开发。** 参见[复现步骤与实测结果](docs/evaluation.md#开发快照实测)和[开发路线图](#开发路线图)。

[查看未完成任务](https://github.com/neobinary997/OpsPilot/issues?q=is%3Aissue%20is%3Aopen%20sort%3Acreated-asc) · [查看已完成任务](https://github.com/neobinary997/OpsPilot/issues?q=is%3Aissue%20is%3Aclosed) · [技术设计与流程图](docs/architecture.md) · [评测方案](docs/evaluation.md)

## 启动本机诊断服务

先启动 [orders 实验环境](docs/evaluation.md#开发快照实测) 和本机 PostgreSQL 开发库 `queue11_dev`。在仓库根目录运行以下命令，已有配置文件会保留。

```bash
uv sync --locked --package opspilot
docker port opspilot-queue-11-dev 5432
cp -n .env.example .env
```

按 [.env.example](.env.example) 填写本机配置。进程环境变量优先于根目录 `.env`，未设置时使用模板中的默认值。配置变更后重启。请勿提交凭据或将其放进报告链接。

| 配置 | 用途 |
| --- | --- |
| `DATABASE_URL` | 必填。将模板中的端口替换为上一步查到的本机端口。仅支持 127.0.0.1 上的 queue11_dev。首次启动创建缺失的 schema 和表，飞书开启使用 opspilot_dev，关闭使用 opspilot_local，两者的报告和队列独立保存。 |
| `ALERT_WEBHOOK_SECRET`、`REPORT_ACCESS_TOKEN` | 必填。分别使用独立的随机值，至少 32 位可见 ASCII 字符，不含空格。前者验证告警来源，后者授权诊断 API 和报告访问。 |
| `APP_BASE_URL` | 监听和报告链接共用的本机地址，默认 http://127.0.0.1:18090，仅可调整端口。 |
| `PROMETHEUS_URL`、`LOKI_URL` | 默认使用本机 19090、13100 端口。旁路告警实验可将 Prometheus 切换为 http://127.0.0.1:29090。 |
| `LLM_MODE` | 默认 offline，执行固定检查。切换为 openai 时必须填 `LLM_API_KEY`、`LLM_BASE_URL`（如 https://example.org/v1）和 `LLM_MODEL`。模型须支持 Chat Completions 工具调用及用量统计。仅本机可用 HTTP。单次请求超时 `LLM_TIMEOUT` 默认 30 秒，仍受诊断总预算限制。 |
| `FEISHU_ENABLED` | 默认 false，仅本地记录通知。开启需填 `FEISHU_APP_ID`、`FEISHU_APP_SECRET`、`FEISHU_CHAT_ID`。仅使用已授权、已添加机器人的开发测试群，应用须有发消息和更新卡片权限。 |

**初始化与升级**。空开发库首次启动前，使用有建表权限的开发账号执行 `uv run --package opspilot python -m opspilot.migrate`。启动只检查 Alembic 版本，运行账号需要读写业务表、使用序列及读取版本表。飞书启用与禁用分别对应 `opspilot_dev`、`opspilot_local`，需分别初始化。

已有库须单独批准。先停写、备份目标 schema 并在隔离副本恢复，记录诊断、报告、检查点和队列行数及剩余预算。版本 0001 接管符合基线的表，0002 增加索引。缺少 `format_version` 的旧 JSON 按 v1 解析，新记录显式写 v1。未知检查点须人工核对，禁止清除预算后重跑。升级后核对行数、历史报告引用和未完成任务预算，再恢复服务。失败保持停写，检查版本与表结构，禁止强行标记版本。仅 0002 回退到 0001 时，可在隔离演练中调用 `migrate(conn, "0001")` 移除索引。跨基线恢复使用升级前备份及匹配的旧程序。

确认模型供应方可接收脱敏开发证据后再开启真实调用。每个开发库只运行一个服务进程。

```bash
uv run --package opspilot python -m opspilot
# 在另一个终端检查服务及数据库
curl -fsS http://127.0.0.1:18090/ready
```

按 Ctrl+C 停止服务。就绪检查不产生模型费用。打开本机 [API 文档](http://127.0.0.1:18090/docs)，使用报告令牌作为 Bearer 凭据。向 `POST /diagnoses` 提交 orders、唯一 request_id、event_id 和 pair。baseline 与 incident 只填写相邻等长的 start、end 时间窗，各不超过一小时。用返回的 diagnosis_id 打开 `/reports/{diagnosis_id}`，浏览器用户名为 `developer`，密码为报告令牌。飞书链接仅可在运行服务的电脑上打开。

版本 0003 将协调器快照拆成调查、告警、成员、待调度和待通知记录。仅在停写期间升级，核对事件唯一键、关联数量、未处理意图和历史报告后再切换。旧快照只用于核对，切换后不会同步更新。已有新写入时禁止直接降级，先停写、导出增量、恢复同版本备份并核对增量。历史记录默认保留，轮询只选取活动调查和待处理意图，清理策略另行审批。初期运行单套服务，同一诊断目标通过 PostgreSQL 事务锁串行关联告警。

**验证告警联调**。在已有实验环境旁启动 [旁路 Alertmanager](lab/compose.alerting.yaml)。将 `ALERT_WEBHOOK_TOKEN_FILE` 指向仅含同一告警密钥、容器可读的本机文件，沿用 18090 端口。不要同时运行占用该端口的 active 演练脚本。

```bash
docker compose --env-file /dev/null -f lab/compose.alerting.yaml up -d --pull never --no-build
uv run python -c 'from lab.loadtest.replay import window; [window(mode, False, 12) for mode in ("normal", "hold", "recovery")]'
```

确认实验服务有订单流量，旁路 Prometheus 已完成抓取。核对 `POST /webhooks/alertmanager` 的 firing、enqueue、started、collect、report 和 recover 记录，确认测试群原卡片更新及授权报告可读。按诊断编号统计 `model request` 和 `model response`，记录模型名、调用次数和工具执行轨迹。报告出现降级提示或 trace 含 fallback 时单独计分。关闭旁路可用 `docker compose --env-file /dev/null -f lab/compose.alerting.yaml stop`。离线回放仍可独立运行 `uv run --package opspilot python -m evals.runners.runtime`。

## 最终用起来是什么样

**[跟着值班工程师走一遍：订单详情变慢，要不要扩连接池？](docs/product-story.md)**

| 使用场景 | 如何使用 | 交付顺序 |
| --- | --- | --- |
| 夜间告警 | [主动告警](https://github.com/neobinary997/OpsPilot/issues/9) 自动启动诊断，飞书推送摘要，授权用户打开 Web 报告页复核证据 | P0 |
| 手机上收到同事反馈 | 在群里 @ [飞书机器人](https://github.com/neobinary997/OpsPilot/issues/8)，在卡片上继续追问，点开网页查看同一份报告 | P1 |
| 在电脑前查问题 | [完整 Web 工作台](https://github.com/neobinary997/OpsPilot/issues/7) 支持手动排查、历史会话和报告导出 | P2 |

三个入口共用同一套诊断服务。网页和飞书之间切换时保留诊断编号、时间窗和追问记录。主动告警只触发排查，不自动修改系统。

验收时用同一句提问回放不同数据。连接池持续满载且有等待时，助手应指出请求卡在哪里。拿掉关键证据后，它应说明还缺什么。若证据指向下游调用，它应改变排查方向。

## 技术栈与仓库布局

首版采用单仓库、模块化单体。FastAPI 接收入站请求，Worker 执行诊断，两者共用 Python 后端。用 asyncio、Pydantic 和模型 SDK 自研 Agent 执行循环，重点验证动态取证、证据校验、预算控制和中断恢复。首版不引入 LangChain 或 LangGraph。

| 目标目录 | 职责 |
| --- | --- |
| `apps/backend/` | 诊断服务与内嵌的 Agent Runtime，使用 PostgreSQL 保存任务和检查点 |
| `apps/web/` | React + TypeScript 报告页与工作台 |
| `lab/` | 独立运行 Java 订单服务、模拟下游、故障注入和压测 |
| `evals/` | 离线回放、标准答案、评分与技术对照 |
| `infra/` | PostgreSQL、Prometheus、Loki 和 Grafana 配置 |

上述目录随功能逐步建立。详见[模块边界](docs/architecture.md#仓库与后端模块)和[技术对照实验](docs/evaluation.md#技术对照实验)。

## 开发路线图

**#1 验收后优先做 #14。** #10、#11、#13 可并行开发。单人开发建议优先跑通一份可复核的报告，再接入完整告警链路。

1. 用 #1 在 `lab/` 复现故障，保存脱敏的指标和日志作为开发样本。先确认人工可区分故障，最终评测样本另留。
2. 用 #14 实现内嵌 Agent Runtime，再用 #2 跑通只读取证、证据校验与报告，随后验证 #4 的安全与降级。#13 为 #9 联调提供真实 SQL 信号。
3. #10、#11 可提前用模拟输入开发。#2 完成后接入 #12，待 #9 的前置任务齐备后联调，随后用 #5 验证排查效率和诊断可靠性。
4. P1 优先做 [#15 代码级根因分析](https://github.com/neobinary997/OpsPilot/issues/15)，#8 飞书交互可并行。P2 在 #15 验收后开展 #3 案例检索（RAG）与 #7 完整 Web 工作台，最后由 #6 联合验收。

L2 和 L3 表示诊断深度，P0、P1、P2 表示交付顺序。L2 先回答请求卡在哪里。L3 再结合部署版本、代码路径与运行时证据解释为什么卡住。例如，发现连接归还前存在阻塞调用时，还要核实故障请求是否走过这条路径。详见[代码调查的证据要求](docs/architecture.md#l3-代码级根因分析)。

| 优先级 | GitHub 任务 | 前置任务 | 完成标志 |
| --- | --- | --- | --- |
| P0 | [#1 搭建订单服务与三类可复现故障](https://github.com/neobinary997/OpsPilot/issues/1) | 无 | 复现三类故障，对比正常、故障和恢复窗口 |
| P0 | [#10 告警事件去重、聚合与诊断冷却](https://github.com/neobinary997/OpsPilot/issues/10) | 无 | 重复告警不重复诊断，关联事件按策略合并 |
| P0 | [#11 PostgreSQL 诊断队列、优先调度与故障接管](https://github.com/neobinary997/OpsPilot/issues/11) | 无 | 验证优先级、排队超时、重启恢复和接管 |
| P0 | [#14 实现内嵌 Agent Runtime、执行预算与检查点恢复](https://github.com/neobinary997/OpsPilot/issues/14) | #1 | 可回放多轮调查，中断后沿用原预算恢复 |
| P0 | [#2 实现只读取证、规则校验与可复核诊断报告](https://github.com/neobinary997/OpsPilot/issues/2) | #1、#14 | 结论可追溯，证据不足时拒绝归因 |
| P0 | [#13 SQL 指纹、耗时直方图与退化判定](https://github.com/neobinary997/OpsPilot/issues/13) | #1 | 区分单次慢查询与相对基线退化 |
| P0 | [#4 诊断安全边界、调用预算与降级验证](https://github.com/neobinary997/OpsPilot/issues/4) | #2 | 限制只读权限与调用预算，验证失败降级 |
| P0 | [#12 飞书主动通知与最小授权 Web 报告页](https://github.com/neobinary997/OpsPilot/issues/12) | #2 | 启动即发卡片，原卡更新，报告逐次鉴权 |
| P0 | [#9 告警触发只读诊断、飞书推送与恢复跟踪联调](https://github.com/neobinary997/OpsPilot/issues/9) | #1、#2、#4、#10、#11、#12、#13 | 无需提问即可收到报告，恢复后仍能复核 |
| P0 | [#5 验证新手排查效率与诊断可靠性，分阶段完成技术对照](https://github.com/neobinary997/OpsPilot/issues/5) | #9 | 新手找到正确方向的中位耗时降低至少 50%，准确率不下降 |
| P1 | [#15 L3 代码级根因分析与运行时证据验证](https://github.com/neobinary997/OpsPilot/issues/15) | #9 | 引用部署版本和执行证据，能确认根因或说明缺口 |
| P1 | [#8 飞书群提问、继续追问与重新诊断](https://github.com/neobinary997/OpsPilot/issues/8) | #9 | 追问沿用上下文，重新诊断保留原报告 |
| P2 | [#3 可关闭的故障案例检索与增益验证](https://github.com/neobinary997/OpsPilot/issues/3) | #2、#15 | 对照开启与关闭检索的收益和误导风险 |
| P2 | [#7 完整 Web 工作台、跨端追问与报告导出](https://github.com/neobinary997/OpsPilot/issues/7) | #8、#15 | 跨端复核同一会话，导出脱敏报告 |
| P2 | [#6 三种入口联合验收与跨设备复现](https://github.com/neobinary997/OpsPilot/issues/6) | #5、#7、#8、#9、#3、#15 | 在干净环境复现三条路径，附截图和失败案例 |

#4 的模拟审批留待后续，不阻塞 P0。#5 在 P0 比较固定流程与只读 Agent，P2 随 #3 补充检索对照、随 #7 验证三种入口。#15 单独评测代码调查的增益。

## 换设备后如何接着做

1. 从上方未完成任务进入，按阶段查看验收清单和最新评论。
2. 暂停前在对应 Issue 留下已验证结果、关联提交、阻塞点和下一个具体动作。长期有效的设计决定同步写进仓库文档。
3. 验收通过后附复现步骤或脱敏截图，再关闭 Issue。进度以 Issues 为准。

仓库只保留合成数据和脱敏实验记录。首版不接生产系统，不执行真实重启或配置变更。
