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

### 2.3 面向应用的接口

由可信启动入口提供 AgentFactory 和认证后的 CallContext。运行 `uv run --locked --offline --no-env-file python -m examples.offline` 可验证[完整离线示例](../examples/offline.py)，无需 SDK 或外部服务。

```python
framework = AgentFramework(factory)
agent = framework.get_agent("uppercase", context)
run = await agent.execute("hello", context)
async for event in framework.events(run.id, context):
    print(event.sequence, event.kind, event.text)
final = await framework.wait(run.id, context)
record = framework.get_run(run.id, context)
```

`list_agents(context)` 只列出已授权的业务 ID。`execute` 新建平台会话，返回初始记录。订阅从头回放并跟随新事件，等待和查询共用同一次执行。Runtime 必须支持流式执行。

以下示例使用已授权、启用 `persist = true` 且支持续聊的定义。启动程序提供可信的 `factory`、`agent_id`、`context` 和私有目录中的数据库路径 `history_path`。第 3 节的离线 CLI 示例仅演示单次调用。

```python
from agent_foundry.storage import SQLiteRunStore

with SQLiteRunStore(history_path) as store:
    framework = AgentFramework(factory, store=store)
    agent = framework.get_agent(agent_id, context)
    first = await agent.execute("列出已有结果", context)
    result = await framework.wait(first.id, context)
    if result.status == "COMPLETED":
        followup = await agent.resume(first.session_id, "第一项的依据是什么？", context)
        final = await framework.wait(followup.id, context)
```

追问沿用平台会话 ID，每次生成独立执行 ID。按原主体、范围、业务 ID、版本、资源和原有授权上限校验，授权收窄、配置变化、旧版本或原生历史缺失时拒绝恢复。共享会话存储的框架也不能同时追问同一会话。

用 `await framework.cancel(run.id, context)` 取消指定执行。重复取消返回原终态。终态可先于底层清理完成，运行中的会话和并发名额在清理结束后才释放。排队取消不启动引擎。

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

示例中的服务、模型、角色指令和订单技能用于说明装配关系。CLI 的默认启动入口只加载仓库提供的离线定义。接入实际开发配置时，由可信启动程序指定资源、定义和授权，不能从消息或标准输入导入配置。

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

定义加载器检查字段、版本唯一性和指令文件，资源目录分别校验供应商、服务与技能。跨文件的引用、协议兼容性和工具上限由实例工厂统一校验。无效定义不得悄悄切换供应商、扩大工具范围或以空技能继续发布。凭据只引用环境变量名。只有可信配置可以定义 stdio 启动命令和服务地址，用户消息不能修改它们。

### 从旧单引擎 CLI 迁移

在仓库根目录运行以下命令，输出分别为 `HELLO` 和 `hello`。两份定义都使用本地模拟引擎，无需登录或调用模型。

```sh
uv run --locked --offline --no-env-file python -m agent_foundry --agent uppercase Hello
printf 'Hello' | uv run --locked --offline --no-env-file python -m agent_foundry --agent lowercase -
```

| 原配置或参数 | 现在的填写位置 |
|---|---|
| `--agent` 指定引擎 | 命令行选择业务 `id`，定义的 `runtime` 指定引擎 |
| `timeout`、`persist` | 业务定义的同名字段 |
| `[providers.<引擎>]` 和 `name` | 资源文件的 `[providers.<资源 ID>]`，显式指定 `protocol`，业务定义用 `provider` 引用 |
| `[mcp.<名称>]` | 资源文件的 `[servers.<名称>]` 限制工具上限，定义的 `[tools]` 和主体授权进一步收窄 |
| `[skills].directories` | 资源文件登记目录，定义的 `skills` 按名称逐项引用 |

CLI 不再自动读取 `agent-foundry.toml`，移除了覆盖配置、供应商、模型、凭据引用、超时及持久化的命令行选项。普通消息无需故障证据。[初诊指令和证据要求](../examples/config/sre/instructions.md)由业务定义维护，默认演示身份没有运维权限。旧的 Python 函数 `load_runtime` 仍供单引擎回归使用。

自定义启动程序可用 [build_framework](../agent_foundry/bootstrap.py) 组装基座，再将 `startup=lambda: (framework, context)` 传给 CLI 的 `main`。启动程序负责提供已认证的上下文和授权规则。仓库的 [offline_application](../agent_foundry/demo.py) 只注册本地模拟引擎，演示身份仅可调用 [uppercase](../examples/config/offline/uppercase/agent.toml) 和 [lowercase](../examples/config/offline/lowercase/agent.toml)。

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

已按[基座路线图 #93](https://github.com/neobinary997/agent-foundry/issues/93) 实现 #96～#109 的通用执行路径。阶段一验收结果见本节下方。

| 入口 | 当前行为 |
|---|---|
| [AgentFactory](../agent_foundry/factory.py) | 按业务 ID 和版本解析定义、资源和 Runtime。校验协议和能力，每次调用重新计算授权。 |
| [AgentFramework](../agent_foundry/framework.py) | 单个 asyncio 事件循环内提交、订阅、等待和查询。会话绑定主体、范围、版本、引擎、供应商和内部原生映射。权限撤销后拒绝读取，包含执行时工具权限收窄的情况。 |
| [Scheduler](../agent_foundry/scheduler.py) | 每个框架默认最多同时执行 4 项，另有 64 个排队名额，排队限时 30 秒。队满在创建记录前抛出 `asyncio.QueueFull`。取得名额后单独计算定义中的 `timeout`。 |
| [RunStore](../agent_foundry/runs.py) | 默认在内存保存有序事件和唯一终态。原生 ID、工具参数和原始工具返回值不写入执行事件。默认遮蔽常见凭据字段，应用仍须提供脱敏数据，并可注入领域脱敏函数。 |
| [SQLiteRunStore](../agent_foundry/storage.py) | 按需启用，单实例独占本地文件。`persist = false` 的记录仅留在内存。持久化会话的状态、事件与原生映射在同一事务中更新。 |
| [SDK 适配层](../agent_foundry/sdk.py) | 统一消息、可观测工具及结果、用量和失败事件。工具参数与原始返回值不写入工具事件。未知用量与次数保留为 None。 |
| [MCP 网关](../agent_foundry/gateway.py) | 隔离模式通过临时回环地址转发到获准的 stdio 或 HTTP 服务。工具发现、调用和返回均复核权限。对象归属仍需可信工具或服务端独立校验。 |
| [CLI](../agent_foundry/__main__.py) | 按业务 ID 选择已授权的定义，使用统一入口提交并只打印一次最终结果。迁移说明见第 3 节。 |

通过基座运行两个内置 SDK 时，必须显式配置供应商，使用内置程序。每次执行隔离环境和工作目录，持久化目录按主体、范围、Agent、平台会话和资源配置分开。授权的纯文本技能随请求传入，禁用原生文件、命令和网络工具。这些限制依赖当前 SDK 行为，无法替代操作系统对不可信进程的隔离。只连接可信的开发服务。

SQLite 文件应放在可信私有目录，新建权限为 `0600`。数据库未加密，原生映射单独保存，授权通过后才读取。SDK 自己的原生历史另存于隔离目录，恢复时需一并保留。启动时将记录和事件载入内存，适合小规模开发。重启后排队中的执行记为 `CANCELLED`，运行中的记为 `FAILED` 并清除不确定的原生映射，均不自动重试。引擎已执行但写入结果失败时同样禁用该映射。

### 自动检查与手动联调

[Offline checks](../.github/workflows/ci.yml) 在推送到 `main` 或提交 PR 时运行。同步锁定依赖后，依次检查格式、Lint、类型和离线单元测试。本地命令见 [AGENTS.md](../AGENTS.md)。常规检查不启动双 SDK 模拟服务。

### 双 SDK 回归基线

改动引擎、MCP 或 Skills 后，使用临时 HOME、模拟凭据和回环服务联调。手动运行 [SDK smoke](../.github/workflows/sdk-smoke.yml) 或在仓库根目录执行以下命令。

```sh
uv run --locked --offline --no-env-file python -m unittest -v \
  tests.sdk_smoke tests.gateway_smoke tests.lifecycle_smoke tests.persistence_smoke
```

| 测试模块 | 阶段一结果 | 验证依据 |
|---|---|---|
| [sdk_smoke](../tests/sdk_smoke.py) | 3/3 通过 | 保留 #74。原生模式和隔离模式各 8 组，覆盖两个 SDK、两种传输及允许和拒绝。核对实际工具调用、个人扩展隔离、越界读取、网络请求及两份定义并发驱动不同 SDK。 |
| [gateway_smoke](../tests/gateway_smoke.py) | 4/4 通过 | 核对撤权、并发发现、连接清理和后端变更。 |
| [lifecycle_smoke](../tests/lifecycle_smoke.py) | 6/6 通过 | #109 在两个 SDK 上分别用同一引擎和模型并发运行两份定义。核对技能、同名工具、流式事件、独立文件和原生历史。拒绝时工具调用为零。跨主体、跨群和撤权后均拒绝访问，取消一方后另一方能继续追问，超时后回环连接关闭。 |
| [persistence_smoke](../tests/persistence_smoke.py) | 2/2 通过 | #107 对两个 SDK 分别重开 SQLite 并重建框架。核对原执行记录、平台及原生会话 ID，再从模拟模型收到的请求确认首轮输入与工具结果得以恢复。 |

- **版本范围**：已在 macOS ARM64、Python 3.12.13、`openai-codex` 和 `openai-codex-cli-bin` 0.179.0、`claude-agent-sdk` 0.2.200 上通过。升级 SDK 或替换 CLI 后需复验。模拟联调未覆盖真实供应商认证。
- **隔离与认证**：Codex 启用 MCP 或 Skills 时同时隔离 `CODEX_HOME` 和 `HOME`，不能假定个人目录的登录态可用。临时目录随执行结束清理。使用自定义供应商时通过 `api_key_env` 引用环境变量，Claude Code 要求该变量已设置。仓库中的自定义供应商、MCP 和 Skills 示例默认关闭。
- **已知警告**：Codex SDK 退出时可能出现 `ResourceWarning: unclosed file`，资源跟踪指向 `openai_codex/client.py` 创建的子进程标准输出和错误管道。Claude Code 可能提示 `unrecognized_model`，测试模型名为 `demo`。两者均未导致本次断言失败。若嵌套沙箱报 `sandbox_apply: Operation not permitted`，应在允许 Codex 创建沙箱的开发环境复验。

### 阶段一 · 让基座可独立复用

[基座综合验收 #110](https://github.com/neobinary997/agent-foundry/issues/110) 在本地干净检出 `1c42bcb87a514ff69a3ef6ada9e4097254a7cd32` 上通过。以下结果对应该提交及其 `uv.lock`，不代表远程工单已关闭。除上述版本外，使用 uv 0.12.1、Ruff 0.17.8、mypy 2.5.0、MCP 2.4.0、h11 0.16.0。

```sh
uv sync --locked --offline
uv run --locked --offline --no-env-file ruff format --check .
uv run --locked --offline --no-env-file ruff check .
uv run --locked --offline --no-env-file mypy
uv run --locked --offline --no-env-file python -m unittest discover -s tests
uv run --locked --offline --no-env-file python -S -m examples.offline
uv run --locked --offline --no-env-file python -S -m agent_foundry --agent uppercase Hello
printf 'Hello' | uv run --locked --offline --no-env-file python -S -m agent_foundry --agent lowercase -
```

离线同步使用本机已有的依赖缓存。Ruff 格式检查 54 个文件，Lint 通过，mypy 严格检查通过 24 个源文件。离线测试 108 项、上方双 SDK 联调 15 项全部通过，无失败或跳过。示例依次输出执行事件和终态、`HELLO`、`hello`。执行前后检出目录均干净。

| 任务 | 验收结论 |
|---|---|
| #96～#100 | 按业务 ID 和版本组装定义、资源、引擎与授权。协议不兼容、资源缺失、工具越权均在执行前拒绝。 |
| #101～#104 | 核对双引擎隔离、按序订阅、唯一终态和授权查询。缺失的用量或工具次数保留为 `None`。 |
| #105～#107 | 首次执行后连续两次追问，三个结果可独立查询。共享会话存储时拒绝并发追问。覆盖旧版本、撤权、排队、取消、超时、跨进程锁、中断写入和重启。禁用持久化或缺少恢复能力时明确拒绝。 |
| #108～#109 | [合成定义测试](../tests/test_cli.py) 增加第三份定义并为相同 ID 切换兼容引擎，调用接口保持不变。核心无领域分支，CLI 不导入具体 SDK，内置适配器在启动入口注册。双 SDK 联调结果见上表。 |

尚未验证真实供应商认证和计费、真实业务服务、生产部署及多实例调度。当前验收范围为合成开发场景，可进入 #94。

#### Standards

从 `13cbb22` 起的 P1 改动未发现违反仓库明确约定的情况。审查提出 4 项维护性建议，均已处理。离线演示改按可信 ID 处理原始消息，消除了对指令文案和换行数的依赖。超时管理移出隔离配置，两种会话存储只共用索引和并发控制，存储编解码与授权查询也改用明确的名称。

#### Spec

审查发现 5 项行为缺陷和 1 项验收记录缺口。#107 修复了重复打开导致的跨进程锁失效、第三方 Runtime 工具原文进入记录、追问写入失败后仍可恢复旧映射。#105 让共享存储的框架互斥追问。#106 在调用引擎前重新检查期限，并补测了超时回调延迟时引擎抛错的竞态。#109 的矩阵、版本、警告和限制见上文。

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
