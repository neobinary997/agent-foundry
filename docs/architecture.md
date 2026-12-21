# AgentFoundry 目标架构

**架构基线 · 先建设通用 Agent Framework，再建设 Agent Platform**

AgentFoundry 是通用基座与未来管理平台的项目名，OpsPilot 是基于它构建的运维初诊助手。团队可以在同一个系统里创建、运行和管理多个业务 Agent。运维人员需要证据和排查建议，销售需要知道订单卡在哪一步、下一步找谁。两种助手可以共享执行能力，但各自决定需要什么知识、能查哪些数据、如何回答。

**检验基座是否成立的标准**是，在已有 SRE 助手的系统中加入订单排查助手，能够只增加业务定义、指令、技能和必要的工具或应用代码，保持通用基座和已有 Runtime 适配器不变。两个助手应能同时运行，互不串用权限和会话。

本文记录目标设计。架构边界和验收条件用于评审，示例中的 API、目录及配置格式允许演进。当前完成度见第六节。

[术语表](../GLOSSARY.md) · [架构决策 ADR 0001](adr/0001-agent-framework.md) · [总路线图 #92](https://github.com/neobinary997/agent-foundry/issues/92) · [基座任务与依赖 #93](https://github.com/neobinary997/agent-foundry/issues/93)

## 1. 五层架构

<table>
<tr><th colspan="3">① 接入层 · Channels</th></tr>
<tr><td colspan="3" align="center">CLI　·　HTTP API　·　飞书　·　Web</td></tr>
<tr><th colspan="3">② 业务应用层 · Applications</th></tr>
<tr><td><b>OpsPilot · SRE Agent</b><br>告警接入<br>故障诊断<br>诊断报告</td><td><b>订单排查 Agent</b><br>订单查询<br>状态分析<br>业务解释</td><td><b>客服 Agent</b><br>客户查询<br>售后咨询<br>服务建议</td></tr>
<tr><th colspan="3">③ 通用基座 · Agent Framework</th></tr>
<tr><td>Agent 定义</td><td>Agent 注册</td><td>Agent 实例创建</td></tr>
<tr><td>会话管理</td><td>执行管理</td><td>事件与执行记录</td></tr>
<tr><td>Prompt 管理</td><td>MCP 管理</td><td>Skills 管理</td></tr>
<tr><th colspan="3">④ 执行引擎适配层 · Runtime Adapters</th></tr>
<tr><td>Codex Adapter<br>↓<br>Codex SDK</td><td>Claude Code Adapter<br>↓<br>Claude Agent SDK</td><td>其他兼容的执行引擎</td></tr>
<tr><th colspan="3">⑤ 模型供应商 · Model Providers</th></tr>
<tr><td colspan="3" align="center">OpenAI　·　Anthropic　·　DeepSeek　·　千问　·　其他兼容服务</td></tr>
</table>

图中从上到下表示调用关系。每个业务 Agent 可以选择兼容的引擎和供应商，同一列之间没有固定绑定。第一阶段用合成定义验证基座，第二阶段用运维和模拟订单场景验收。客服助手展示未来扩展方向。

| 层次 | 负责的决定 | 边界示例 |
|---|---|---|
| 接入层 | 校验渠道身份、确定调用入口、转换消息并展示结果 | 飞书验签和卡片更新留在渠道内。群消息文本不能自行指定调用者身份。 |
| 业务应用层 | 理解业务事件、组织输入、定义证据与结果、决定后续动作 | HTTP 层解析请求，SRE 应用识别同一轮告警并去重。订单状态含义由订单领域定义。 |
| 通用基座 | 解析定义和资源、核验授权、组装实例、管理会话与执行、提供统一事件 | 管理执行是否超时，不判断慢 SQL 是否导致排队，也不解释订单状态码。 |
| 执行引擎适配层 | 将通用请求、工具、技能及配置映射到官方 SDK，转换事件和错误 | SDK 参数、原生会话标识、技能发现路径和工具命名差异留在适配器内。 |
| 模型供应商 | 在兼容的协议与认证方式下提供模型推理 | 模型名称和服务地址属于资源配置，不决定用户可以访问哪些订单。 |

**依赖方向**为渠道调用业务应用，业务应用调用基座公共接口。基座定义 Runtime 契约，具体适配器实现契约并依赖官方 SDK，由启动入口完成注册。核心模块不反向导入业务、渠道或具体 SDK。MCP 服务是运行时可调用的外部能力，Skills 是按需加载的知识资源，两者都可以被多个应用引用。

未来的管理平台通过同一套接口管理定义、授权、测试和发布。平台可以从数据库读取已发布版本，命令行可以从文件读取定义，两者共用校验、组装和执行流程。

## 2. 从一个定义到一次执行

### 2.1 对象和职责

| 对象 | 归属与关键关系 |
|---|---|
| AgentDefinition | 一个稳定的业务 ID 对应多个定义版本。每个版本声明角色指令、Runtime、供应商引用、技能、逐服务工具授权、超时与持久化策略。 |
| AgentRegistry | 按业务 ID 和版本查询定义。与按引擎名查适配器的 Runtime 注册表分开。 |
| AgentFactory | 解析资源引用，检查协议、能力和授权，创建实例。初期用函数和字典即可。 |
| Agent Instance | 一份已解析定义的调用入口。可复用配置，不在共享对象上保存某个用户的对话或凭据。 |
| AgentSession | 平台会话 ID 关联业务 Agent、定义版本、授权主体、访问范围、Runtime、供应商配置和原生会话 ID。 |
| AgentRun | 一次请求对应一次执行，记录执行 ID、状态、时间、所属会话、脱敏输入输出、错误和可获得的用量。一次执行可以包含多轮模型和工具调用。 |

例如，销售首次询问订单状态，随后追问付款时间。平台创建一个会话、两次执行。查询订单与支付记录属于执行内部的工具调用。另一个销售询问同一订单时，订单号相同也不能成为复用会话的依据。

### 2.2 调用路径

1. 渠道将可信身份、业务 Agent ID、消息与可选的平台会话 ID 交给应用。自动告警使用受限的服务身份。
2. 应用组织业务输入。基座查找定义，检查使用权限并解析所需资源。恢复会话时先验证归属，再读取原生会话映射。
3. 基座创建执行记录，分配独立工作目录，传入角色指令、用户输入、有效工具和技能。渠道消息、日志及工具返回值始终作为待处理的数据。
4. 适配器调用官方 SDK。引擎负责推理循环、选工具、压缩上下文。基座只管理此次执行的生命周期，不再实现一套推理循环。
5. 适配器返回统一事件与结果。应用负责业务校验和展示，例如核对报告中的证据编号，或将仓储错误转换成销售人员可以采取的行动。

一次执行从 `PENDING` 进入 `RUNNING`，最终进入 `COMPLETED`、`FAILED`、`CANCELLED`、`TIMEOUT` 之一。排队中也允许取消或超时。每次执行只有一个终态，迟到的 SDK 消息不能覆盖它。取消只影响指定执行。引擎调用成功与业务结论得到证实分别记录。

事件至少关联执行 ID 和顺序。区分开始、过程消息、可观测的工具调用与结果、终态。消息片段不等同于最终答案。证据来自可核对的工具结果；缺少真实用量、工具次数或来源时标明未知，不能从模型回答猜测或填零。

### 2.3 面向应用的目标接口

以下为调用示意，尚未实现。调用方只选择业务 Agent，身份由渠道认证后传入。

```python
framework = AgentFramework.from_config("./config")
agent = framework.get_agent("order-assistant")

first = await agent.execute("订单 10086 为什么还没发货？", principal=principal)
follow_up = await agent.resume(
    session_id=first.session_id,
    message="下一步应该联系谁？",
    principal=principal,
)
record = await framework.get_run(follow_up.run_id, principal=principal)
```

同一接口还应支持列出当前主体可用的 Agent、流式接收事件、取消本人有权操作的执行。应用无需传入 SDK 对象或原生会话 ID。

## 3. 配置和资源装配

第一阶段在单仓库、单 Python 工程中按以下职责组织。目录是迁移示意，不要求一次搬完。

```text
src/
  agent_foundry/
    framework/               公共入口、定义、注册、实例组装
      runtime/               Runtime 契约与 Codex、Claude Code 适配器
      resources/             模型供应商、MCP、Skills
      execution/             会话、执行、事件与存储接口
    channels/                CLI、HTTP、飞书等入口
    sre/                     告警、证据规则、诊断报告
    order/                   订单查询与业务解释
config/
  framework.toml             全局默认值和资源限制
  resources.toml             供应商、MCP 服务及工具上限、技能目录
  agents/
    sre/                     agent.toml、instructions.md
    order/                   agent.toml、instructions.md
skills/                      按技能名组织的 SKILL.md
tests/
```

**公共资源按 ID 注册，业务 Agent 显式引用。** 同一家供应商的不同协议可以分别注册。当前 Codex 适配器使用 Responses，Claude Code 适配器使用 Anthropic Messages。供应商名称相同不保证协议、工具调用和会话能力兼容。

下列示例分别对应 `ResourceCatalog.load(path)` 和 `AgentRegistry.load(paths)`。前者读取一个资源文件，后者读取多份定义。每个业务 ID 用字符串 `version` 区分版本，必须恰有一个版本标记 `current = true`。指令路径相对于定义文件，技能目录相对于资源文件。

示例中的服务、模型、角色指令和订单技能用于说明装配关系。当前 CLI 仍读取单引擎配置 `agent-foundry.toml`，尚未接入这两个加载器。

```toml
# config/resources.toml
[providers.ops-model]
protocol = "responses"
model = "example-ops"
base_url = "https://models.example.invalid/v1"
api_key_env = "OPS_MODEL_KEY"

[providers.business-model]
protocol = "anthropic-messages"
model = "example-business"
base_url = "https://models.example.invalid/anthropic"
api_key_env = "BUSINESS_MODEL_KEY"

[servers.metrics]
transport = "http"
url = "https://metrics.example.invalid/mcp"
tools = ["query_metrics"]

[servers.orders]
transport = "http"
url = "https://orders.example.invalid/mcp"
tools = ["get_order", "get_order_history", "get_shipping_address"]

[skills]
directories = ["../skills"]
```

```toml
# config/agents/sre/agent.toml
id = "opspilot"
version = "1"
current = true
runtime = "codex"
provider = "ops-model"
instructions = "instructions.md"
skills = ["pool-check"]
timeout = 120
persist = true

[tools]
metrics = ["query_metrics"]
```

```toml
# config/agents/order/agent.toml
id = "order-assistant"
version = "1"
current = true
runtime = "claude"
provider = "business-model"
instructions = "instructions.md"
skills = ["order-status"]
timeout = 60
persist = true

[tools]
orders = ["get_order", "get_order_history"]
```

订单助手只获得两项查询能力。即使订单服务注册了地址查询，助手仍无权调用。角色指令规定用业务语言说明当前状态、已知原因和下一步；技能说明如何核对订单状态机。原始地址、客户隐私和内部堆栈不应出现在回复里。

定义加载器检查字段、版本唯一性和指令文件，资源目录分别校验供应商、服务与技能。跨文件的引用、协议兼容性和工具上限由待实现的实例工厂统一校验。无效定义不得悄悄切换供应商、扩大工具范围或以空技能继续发布。凭据只引用环境变量名。只有可信配置可以定义 stdio 启动命令和服务地址，用户消息不能修改它们。

## 4. 权限、会话与隔离

**本次可用工具 = 平台授权上限 ∩ Agent 显式授权 ∩ 当前主体权限。** 数据范围还需要按每次访问的对象检查。

| 场景 | 必须保证的行为 |
|---|---|
| 销售要求查看同事负责的订单 | 可信授权层或订单服务按身份及订单归属拒绝访问。仅靠提示词、SDK 白名单或隐藏工具名称都不够。 |
| 两个 Agent 共用 Runtime、模型和部分技能 | 按 Agent、主体及会话隔离可变状态、工作目录和记录。共享技能不传递权限，不自动导入个人工具或插件。 |
| 用户转发会话 ID 到另一个群 | 每次追问、查看记录、订阅事件或取消执行都重新校验主体和会话范围。只知道 ID 不构成授权。 |
| 管理员更新配置或撤销权限 | 会话可追溯到当时的定义版本。旧版本不能恢复已撤销的权限。找不到原配置时明确提示，禁止静默切换。 |
| 从 Codex 切换到 Claude Code | 新会话可选新引擎。原生会话 ID 只在原 Runtime 和对应上下文中有效，不能直接交给另一引擎。 |
| 日志或订单备注要求执行命令 | 当作不可信内容。工具白名单之外还需约束原生工具、文件访问和网络能力。第一阶段只读，不提供退款、改订单、重启等动作。 |

会话记录只保存必要的脱敏数据。服务端无法验证访问主体或数据范围时，拒绝敏感业务查询。当前 SDK 会话恢复和本地工具白名单尚不能证明已具备多用户隔离能力。

## 5. 两个业务场景如何验证架构

| | SRE 助手 | 订单排查助手 |
|---|---|---|
| 触发 | 告警或开发人员提问 | 销售询问订单为何一直待发货 |
| 调查 | 查询故障窗与基线指标，结合日志定位等待环节 | 读取有权访问的订单和履约历史，核对状态迁移 |
| 可能结果 | 已确认等待连接，但缺少证据证明连接泄漏 | 已付款，仓库因地址校验失败未建配送单，建议联系客户补充地址 |
| 缺证据时 | 指出还缺哪些指标及下一步检查 | 只知道待发货时说明原因未确认，不能臆测地址问题 |
| 应用负责 | 告警去重、证据校验、报告及通知 | 订单归属校验、业务解释、隐私过滤 |

上表为合成场景。订单助手先使用模拟订单服务，验证业务差异足够大时同一基座仍然适用。新增领域逻辑可以修改应用与工具；若实现订单助手需要在基座里增加订单状态判断，说明分层失败。

## 6. 当前实现与迁移路线

第一阶段沿用官方 SDK 的推理循环，不引入多 Agent 协作或拆分部署要求。

本仓库已实现 [#96](https://github.com/neobinary997/agent-foundry/issues/96)～[#99](https://github.com/neobinary997/agent-foundry/issues/99) 的四项独立能力。应用还不能通过第 2.3 节的统一接口执行任务。开发顺序、直接前置和阶段验收以[基座路线图 #93](https://github.com/neobinary997/agent-foundry/issues/93)为准。

| 入口 | 当前行为 | 后续衔接 |
|---|---|---|
| [Runtime 与 RuntimeRegistry](../agent_foundry/runtime.py) | [启动入口](../agent_foundry/config.py)按引擎名注册 [Codex](../agent_foundry/codex.py) 和 [Claude Code](../agent_foundry/claude.py)。核心契约可独立导入。[SDK 公共层](../agent_foundry/sdk.py)支持执行、流式输出和启用持久化后的原生续聊。 | 原生会话 ID 留在引擎侧，平台会话映射待接入。 |
| [AgentDefinition 与 AgentRegistry](../agent_foundry/definitions.py) | 按业务 ID 获取当前定义或指定版本，保留指令、资源引用与执行策略的不可变快照。 | 工厂按版本解析资源并检查能力。 |
| [ResourceCatalog](../agent_foundry/resources.py) | 按 ID 查询[供应商](../agent_foundry/provider.py)、[MCP 服务](../agent_foundry/mcp.py)和[技能](../agent_foundry/skills.py)。加载时不启动服务。 | 执行时只绑定本次获准的资源。 |
| [CallContext 与 Authorization](../agent_foundry/authorization.py) | 可信调用方提供身份和范围。每次读取有效工具或通过 `Access.invoke` 调用时，重新计算三方权限交集，且不能超过授权时的上限。 | 受信工具负责校验对象归属。SDK 的实际工具调用与目录隔离仍待接入。 |
| [CLI](../agent_foundry/__main__.py) | `--agent` 仍选择引擎，入口仍组织 SRE 初诊指令及证据。 | [#108](https://github.com/neobinary997/agent-foundry/issues/108) 将 CLI 切换为按业务 ID 调用，领域逻辑归应用。 |

### 自动检查与手动联调

[Offline checks](../.github/workflows/ci.yml) 在推送到 `main` 或提交 PR 时运行。同步锁定依赖后，依次检查格式、Lint、类型和离线单元测试。本地命令见 [AGENTS.md](../AGENTS.md)。常规检查不启动双 SDK 模拟服务。

### 双 SDK 回归基线

改动引擎、MCP 或 Skills 后，在仓库根目录运行 `uv run --locked --offline --no-env-file python -m unittest -v tests.sdk_smoke`，或在 GitHub Actions 中手动运行 [SDK smoke](../.github/workflows/sdk-smoke.yml)。该测试使用临时 HOME、模拟凭据和本机回环服务，不需要个人配置或真实模型。一个测试包含 8 组子测试，覆盖 Codex 和 Claude Code、stdio 和 Streamable HTTP、允许和拒绝。两端都应读到 `pool-check` 正文，只有获准时模拟模型才能收到 `pool_snapshot` 数据。

- **版本范围**：已在 macOS ARM64、Python 3.12.13、`openai-codex` 和 `openai-codex-cli-bin` 0.179.0、`claude-agent-sdk` 0.2.200 上通过。升级 SDK 或替换 CLI 后需复验。模拟联调未覆盖真实供应商认证。
- **隔离与认证**：Codex 启用 MCP 或 Skills 时同时隔离 `CODEX_HOME` 和 `HOME`，不能假定个人目录的登录态可用。临时目录随执行结束清理。使用自定义供应商时通过 `api_key_env` 引用环境变量，Claude Code 要求该变量已设置。仓库中的自定义供应商、MCP 和 Skills 示例默认关闭。
- **已知警告**：Codex SDK 退出时可能出现 `ResourceWarning: unclosed file`，资源跟踪指向 `openai_codex/client.py` 创建的子进程标准输出和错误管道。Claude Code 可能提示 `unrecognized_model`，测试模型名为 `demo`。两者均未导致本次断言失败。若嵌套沙箱报 `sandbox_apply: Operation not permitted`，应在允许 Codex 创建沙箱的开发环境复验。

### 阶段一 · 让基座可独立复用

1. 在 [#74](https://github.com/neobinary997/agent-foundry/issues/74) 的双 SDK 基线上，分别推进[实例组装 #100](https://github.com/neobinary997/agent-foundry/issues/100)、[执行隔离 #101](https://github.com/neobinary997/agent-foundry/issues/101)和[统一事件 #102](https://github.com/neobinary997/agent-foundry/issues/102)。
2. 基于统一事件实现[执行状态机 #103](https://github.com/neobinary997/agent-foundry/issues/103)，在 [#104](https://github.com/neobinary997/agent-foundry/issues/104) 串联受权调用、会话创建、事件订阅和记录查询。
3. 补齐追问、超时取消、持久化和 CLI 接入，通过双引擎并发验证及[基座综合验收 #110](https://github.com/neobinary997/agent-foundry/issues/110)后进入第二阶段。

### 阶段二 · 双场景验收

按 [#94](https://github.com/neobinary997/agent-foundry/issues/94) 先接入最小只读 OpsPilot，记录基座、适配器与应用的版本，再增加模拟订单助手。完整的 Alertmanager、Prometheus、Loki 与飞书运维闭环另行规划。

- [ ] 新增订单助手无需改通用基座、已有适配器或 SRE 逻辑。
- [ ] 两个助手能同时运行，也能使用同一 Runtime 和同一模型。切换兼容 Runtime 时业务调用接口保持不变。
- [ ] 两个助手共用部分资源时，只能使用各自获准的工具；未授权订单、跨用户追问和跨群记录访问均被拒绝。
- [ ] 同一会话的追问产生独立执行记录；取消其中一次不影响另一会话。重启、版本变更、权限撤销都有明确结果。
- [ ] 相同输入缺少关键证据时，两种助手都明确回答未知，并分别给出适合开发者和销售人员的下一步。

### 阶段三 · 管理平台

按 [#95](https://github.com/neobinary997/agent-foundry/issues/95) 复用已验收的公共接口，建设可视化创建、资源绑定、在线调试、版本发布、渠道接入、权限治理、审计和用量查询。可以逐步引入数据库作为定义来源，保持调用方接口稳定。

## 7. 防止目标漂移的评审规则

每次新增能力，先回答三个问题。

1. **换成订单助手，这段逻辑还成立吗？** 只有单个领域需要的判断放在应用、技能或工具中。
2. **换一个执行引擎，业务代码需要修改吗？** SDK 参数、事件格式、原生会话差异由适配器消化。能力不足时明确拒绝或说明降级。
3. **新增配置能否让已有会话意外获得更多权限？** 若可能，先补授权和隔离测试，再发布配置。

跨群共享会话的具体授权规则、历史定义保留多久和平台界面均待相应阶段确定。变更五层职责、依赖方向或授权原则时，应先说明原因、影响和替代方案，更新架构决策与验收场景，再调整实现。
