# AgentFoundry 目标架构

**架构基线 · 先建设通用 Agent Framework，再建设 Agent Platform**

AgentFoundry 是通用基座与未来管理平台的项目名，OpsPilot 是基于它构建的运维初诊助手。团队可以在同一个系统里创建、运行和管理多个业务 Agent。运维人员需要证据和排查建议，销售需要知道订单卡在哪一步、下一步找谁。两种助手可以共享执行能力，但各自决定需要什么知识、能查哪些数据、如何回答。

**检验基座是否成立的标准**是，在已有 SRE 助手的系统中加入订单排查助手，能够只增加业务定义、指令、技能和必要的工具或应用代码，保持通用基座和已有 Runtime 适配器不变。两个助手应能同时运行，互不串用权限和会话。

本文记录目标设计。架构边界和验收条件用于评审，示例中的 API、目录及配置格式允许演进。当前完成度见第六节。

[术语表](../GLOSSARY.md) · [架构决策 ADR 0001](adr/0001-agent-framework.md) · [现有 SRE MVP 路线图](https://github.com/neobinary997/agent-foundry/issues/73)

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

图中从上到下表示调用关系。每个业务 Agent 可以选择兼容的引擎和供应商，同一列之间没有固定绑定。客服助手展示未来扩展方向，第一阶段只用运维和订单两个场景验证。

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
  providers.toml             按资源 ID 注册的模型连接
  mcp.toml                   受信任的 MCP 服务与工具授权上限
  agents/
    sre/                     agent.toml、instructions.md
    order/                   agent.toml、instructions.md
skills/                      按技能名组织的 SKILL.md
tests/
```

**公共资源按 ID 注册，业务 Agent 显式引用。** 同一家供应商的不同协议可以分别注册。当前 Codex 适配器使用 Responses，Claude Code 适配器使用 Anthropic Messages。供应商名称相同不保证协议、工具调用和会话能力兼容。

以下配置仅说明目标引用关系，不应直接粘贴到当前单 Agent 配置中。服务和模型均为占位示例。

```toml
# config/providers.toml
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
```

```toml
# config/mcp.toml
[servers.metrics]
transport = "http"
url = "https://metrics.example.invalid/mcp"
tools = ["query_metrics"]

[servers.orders]
transport = "http"
url = "https://orders.example.invalid/mcp"
tools = ["get_order", "get_order_history", "get_shipping_address"]
```

```toml
# config/agents/sre/agent.toml
id = "opspilot"
name = "OpsPilot"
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
name = "订单排查助手"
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

加载时检查重复 ID、缺失引用、协议不匹配、越权工具及缺失技能。无效定义不得悄悄切换供应商、扩大工具范围或以空技能继续发布。凭据只引用环境变量名。只有可信配置可以定义 stdio 启动命令和服务地址，用户消息不能修改它们。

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

当前仓库已接入两种执行引擎，支持共享 MCP 和 Skills。业务 Agent 与平台会话接口仍待实现。

| 现有位置 | 已有能力与缺口 | 迁移方向 |
|---|---|---|
| [公共类型](../agent_foundry/__init__.py) 与 [SDK 公共层](../agent_foundry/sdk.py) | 当前 Agent 接口实际描述执行引擎，直接暴露原生会话 ID | 下移为 Runtime 契约；在上层新增业务 Agent、平台会话与执行记录。 |
| [Codex](../agent_foundry/codex.py) 与 [Claude Code](../agent_foundry/claude.py) | 已通过官方 SDK 执行、流式返回和续聊。持久化目录分别依赖供应商或技能内容 | 保留适配器，补齐按主体隔离、工具事件和能力差异处理。 |
| [配置加载](../agent_foundry/config.py) 与 [模型配置](../agent_foundry/provider.py) | 当前 agent 字段选择引擎，供应商按引擎名查找 | 将引擎注册、供应商资源和多份业务定义分开，再由工厂组装。 |
| [MCP](../agent_foundry/mcp.py) 与 [Skills](../agent_foundry/skills.py) | 当前使用全局资源列表。两个 SDK 已用本机模拟模型验证同一技能及工具 | 保留传输和加载逻辑，增加按 Agent 绑定与按主体收窄权限。 |
| [CLI](../agent_foundry/__main__.py) | 运维问题、证据输入与初诊指令写在入口中 | CLI 负责路由与呈现，业务指令和证据规则归 SRE 应用。 |

### 双 SDK 回归基线

按 [AGENTS.md](../AGENTS.md) 同步锁定依赖并完成离线检查后，在仓库根目录显式运行 `uv run --locked --no-env-file python -m unittest tests.sdk_smoke`。该测试使用临时 HOME、模拟凭据和本机回环服务，不需要个人配置或真实模型。一个测试包含 8 组子测试，覆盖 Codex 和 Claude Code、stdio 和 Streamable HTTP、允许和拒绝。两端都应读到 `pool-check` 正文，只有获准时模拟模型才能收到 `pool_snapshot` 数据。

- **版本范围**：已在 macOS ARM64、Python 3.12.13、`openai-codex` 和 `openai-codex-cli-bin` 0.179.0、`claude-agent-sdk` 0.2.200 上通过。升级 SDK 或替换 CLI 后需复验。模拟联调未覆盖真实供应商认证。
- **隔离与认证**：Codex 启用 MCP 或 Skills 时同时隔离 `CODEX_HOME` 和 `HOME`，不能假定个人目录的登录态可用。临时目录随执行结束清理。使用自定义供应商时通过 `api_key_env` 引用环境变量，Claude Code 要求该变量已设置。仓库中的自定义供应商、MCP 和 Skills 示例默认关闭。
- **已知警告**：Codex SDK 退出时可能出现 `ResourceWarning: unclosed file`，资源跟踪指向 `openai_codex/client.py` 创建的子进程标准输出和错误管道。Claude Code 可能提示 `unrecognized_model`，测试模型名为 `demo`。两者均未导致本次断言失败。若嵌套沙箱报 `sandbox_apply: Operation not permitted`，应在允许 Codex 创建沙箱的开发环境复验。

### 阶段一 · 让基座可独立复用

1. 基于 [#74](https://github.com/neobinary997/agent-foundry/issues/74) 的双 SDK 回归基线，区分现有 Runtime 和未来业务 Agent，确保现有单助手调用有迁移路径。
2. 建立公共资源注册、定义加载与工厂，支持同一进程内按 ID 获取多个业务 Agent。定义与实例组装不依赖 HTTP、飞书或数据库。
3. 增加可信调用上下文、会话映射、执行事件、超时与取消，验证并发隔离。补齐最小持久化，验证重启后查记录和恢复受权会话。

### 阶段二 · 双场景验收

用 SRE 和模拟订单助手验收以下条件。原有 SRE MVP 仍是业务交付目标。

- [ ] 新增订单助手无需改通用基座、已有适配器或 SRE 逻辑。
- [ ] 两个助手能同时运行，也能使用同一 Runtime 和同一模型。切换兼容 Runtime 时业务调用接口保持不变。
- [ ] 两个助手共用部分资源时，只能使用各自获准的工具；未授权订单、跨用户追问和跨群记录访问均被拒绝。
- [ ] 同一会话的追问产生独立执行记录；取消其中一次不影响另一会话。重启、版本变更、权限撤销都有明确结果。
- [ ] 相同输入缺少关键证据时，两种助手都明确回答未知，并分别给出适合开发者和销售人员的下一步。

### 阶段三 · 管理平台

在前两阶段通过后，再建设可视化创建、资源绑定、在线调试、版本发布、渠道接入、权限治理、审计和用量查询。可以逐步引入数据库作为定义来源，保持调用方接口稳定。第一阶段不自研推理循环、不引入多 Agent 协作，不以独立部署每个模块为目标。

### 现有任务如何归属

以下是拆分建议，未变更 GitHub 上的任务和依赖。

- [#77](https://github.com/neobinary997/agent-foundry/issues/77) 和 [#79](https://github.com/neobinary997/agent-foundry/issues/79) 分出通用请求、会话和执行记录；调查、证据与告警关联保留在 SRE。
- [#83](https://github.com/neobinary997/agent-foundry/issues/83) 分出通用执行控制，告警去重和恢复通知归 SRE。[#84](https://github.com/neobinary997/agent-foundry/issues/84) 通过基座调用 SRE 助手。
- [#85](https://github.com/neobinary997/agent-foundry/issues/85) 把飞书身份与消息路由做成可复用渠道。指标、日志、运维技能和故障验收继续归属 [SRE MVP](https://github.com/neobinary997/agent-foundry/issues/73)。

## 7. 防止目标漂移的评审规则

每次新增能力，先回答三个问题。

1. **换成订单助手，这段逻辑还成立吗？** 只有单个领域需要的判断放在应用、技能或工具中。
2. **换一个执行引擎，业务代码需要修改吗？** SDK 参数、事件格式、原生会话差异由适配器消化。能力不足时明确拒绝或说明降级。
3. **新增配置能否让已有会话意外获得更多权限？** 若可能，先补授权和隔离测试，再发布配置。

跨群共享会话的具体授权规则、历史定义保留多久、旧版配置兼容期限和平台界面均待相应阶段确定。变更五层职责、依赖方向或授权原则时，应先说明原因、影响和替代方案，更新架构决策与验收场景，再调整实现。
