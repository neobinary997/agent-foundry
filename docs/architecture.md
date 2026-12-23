# AgentFoundry 系统架构设计

## 1. 背景与定位

**AgentFoundry** 是一个面向单家企业内部使用的**多 Agent 管理与运行平台（Control Plane + Runtime）**，以单机模块化单体部署。系统通过统一的 Web 管理端集中管理大模型厂商与模型、远程 MCP 工具、Agent 实例以及外部办公 IM 接入渠道，使企业内部员工能够直接在飞书（后续可扩展企微、钉钉、Slack）中与不同职责的 Agent 对话并驱动多步自主任务执行。

---

## 2. 技术栈选型

| 维度 | 选型 | 选型理由 |
| :--- | :--- | :--- |
| 运行时 | **Java 25 LTS** | 最新 LTS 版本；原生虚拟线程 + JEP 491 消除 `synchronized` pinning，极适合高并发长连接 SSE 与工具 I/O |
| 后端框架 | **Spring Boot 4.x**（Maven，如 `4.2.1`） | 处于活跃维护期，原生支持 Java 25，生态成熟 |
| 数据访问层 | **MyBatis**（`mybatis-spring-boot-starter` `4.1.x`） | 统一使用 XML Mapper 管理 SQL，SQL 可控且便于调优与排查 |
| LLM 协议客户端 | **OkHttp**（`okhttp` + `okhttp-sse`） | 自研轻量级大模型流式协议客户端，零重型框架黑盒，方便第一时间跟进厂商协议更新 |
| 远程 MCP 客户端 | **MCP 官方 Java SDK**（`io.modelcontextprotocol.sdk:mcp` `2.2.x`） | 官方纯协议层实现（原生对齐 Jackson 3 + JDK `HttpClient`），内置 `STREAMABLE_HTTP` / `SSE` 双传输与 JSON-RPC 2.0 握手，免手写传输状态机且不引入重型 Agent 框架 |
| 飞书接入 | 飞书官方 `oapi-sdk` | 原生支持 WebSocket 长连接（无需公网回调域名）与 CardKit 2.0 流式卡片 |
| 持久化 | **MySQL 8.x** + Flyway | 企业内部标配，满足配置管理、会话上下文、幂等去重与运行追踪 |
| Web 前端 | **React + TypeScript + Vite** | 覆盖后台配置管理 + 内置 Playground 调试对话页 |
| 部署形态 | **单机单体** | 无需引入 Redis / MQ 等额外中间件，靠进程内按 Session 串行队列满足并发一致性 |

---

## 3. 分层架构总览

```mermaid
flowchart TB
    subgraph Clients["接入入口"]
        WebUI["React Web 管理端<br/>(配置管理 + Playground)"]
        Feishu["飞书 IM<br/>(WebSocket 长连接 + CardKit 2.0)"]
        FutureIM["未来扩展渠道<br/>(企微 / 钉钉 / Slack)"]
    end

    subgraph App["AgentFoundry 单体服务 (Spring Boot 4 + Java 25)"]
        AdminAPI["Admin REST API<br/>(Provider / Model / MCP / Agent / Channel / Run)"]
        Playground["Web Playground SSE 适配层"]
        ChannelLayer["Channel 接入层<br/>(ChannelAdapter SPI / Channel Inbox 收件箱 / 飞书适配器)"]
        SessionLayer["Session 与调度层<br/>(单机按 SessionKey 串行队列 / 上下文读写 / 发言人标记)"]
        Runtime["Agent Runtime 核心引擎<br/>(AgentExecutor SPI / NativeAgentExecutor / AgentEvent)"]
        ModelGW["Model Gateway (OkHttp)<br/>(OpenAI Compatible / Anthropic)"]
        McpClient["MCP Client (Official Java SDK)<br/>(Streamable HTTP / SSE + 结果截断)"]
        Persist["Persistence & Crypto<br/>(MyBatis XML Mapper + AES-GCM 凭据加密)"]
    end

    subgraph External["外部服务"]
        LLMs["大模型厂商 API<br/>(OpenAI / DeepSeek / Anthropic / Gemini兼容)"]
        McpServers["远程 MCP Servers<br/>(查询与安全工具服务)"]
        MySQL[("MySQL 8")]
    end

    WebUI --> AdminAPI
    WebUI --> Playground
    Feishu <--> ChannelLayer
    FutureIM -.-> ChannelLayer

    Playground --> SessionLayer
    ChannelLayer --> SessionLayer
    SessionLayer --> Runtime
    Runtime --> ModelGW
    Runtime --> McpClient
    Runtime -.->|AgentEvent 流式回调| Playground
    Runtime -.->|AgentEvent 流式回调| ChannelLayer

    AdminAPI --> Persist
    SessionLayer --> Persist
    Runtime --> Persist
    Persist --> MySQL

    ModelGW --> LLMs
    McpClient --> McpServers
```

### 各层核心职责与边界

1. **Admin REST API（控制面）**
   - 负责厂商、模型、MCP Server、Agent、Channel 的 CRUD、连接测试、MCP 工具同步、渠道动态启停与运行记录查询。
2. **Channel 接入层 & Web Playground（接入面）**
   - 通过统一的 `ChannelAdapter` SPI 屏蔽不同 IM 的接入机制（入站消息标准化、出站流式卡片更新与能力降级）。
   - `ChannelLifecycleManager` 在事务提交后处理热启停，按渠道隔离连接与事件队列。`ChannelInboxService` 负责消息去重、过期、补处理以及向 `SessionDispatcher` 投递。
   - 采用 **Channel Inbox（入站收件箱）** 模式将外部渠道与 Agent 解耦：渠道收到的外部消息先落 `channel_inbound_message` 做幂等留存；渠道未绑定 Agent 或 Agent 被临时禁用时，消息以 `PENDING_AGENT` 排队并向用户返回友好提示，待绑定/恢复后按序补跑。
   - Web Playground 作为特殊的内置 SSE 通道，复用同一套 Session 与 Agent Runtime，便于快速调优 Prompt 和排查工具调用。
3. **Session 与调度层（会话面）**
   - 负责维护单机进程内按 `session_key` 隔离的串行执行队列，保证同会话按序执行、跨会话高并发。
   - 负责加载/落盘多轮上下文历史，并在群聊场景下自动附加发言人标识。
4. **Agent Runtime（执行面）**
   - 平台核心执行引擎，与具体 IM 彻底解耦，通过可插拔的 **`AgentExecutor` SPI** 屏蔽具体执行内核实现。
   - 一期默认实现 **`NativeAgentExecutor`**，驱动标准的 `模型流式推理 → 解析 Tool Calls → 调用 MCP 工具 → 截断回填 → 下一轮推理` 循环，全程发射统一的 `AgentEvent` 事件流，并执行 `max_steps`、单工具超时、总超时等安全护栏。
   - 架构预留扩展点，后续可在不改动 Channel、Session 与前端流式消费逻辑的前提下，平滑接入 `CLAUDE_CODE_CLI`、`CODEX_CLI` 等外部 CLI 执行引擎。
5. **Model Gateway & MCP Client（协议适配面）**
   - **Model Gateway**：基于 OkHttp + `okhttp-sse` 自研，屏蔽 `OPENAI`（及 OpenAI-Compatible）与 `ANTHROPIC` 两套协议差异，输出统一的流式增量与工具调用结构。
   - **MCP Client**：基于官方轻量协议库 `io.modelcontextprotocol.sdk:mcp`（底层使用 JDK `HttpClient` 与 Jackson 3）封装，支持 MCP `STREAMABLE_HTTP` 与 `SSE` 两种远程传输方式，提供工具列表发现（`tools/list`）、工具调用（`tools/call`）、多 MCP 命名空间防重名路由以及返回值截断保护。

---

## 4. 端到端核心执行链路

```mermaid
sequenceDiagram
    actor User as 飞书用户/群成员
    participant FS as 飞书平台
    participant Ch as FeishuChannelAdapter
    participant Sess as SessionDispatcher
    participant RT as AgentRuntime (Loop)
    participant LLM as ModelGateway (OkHttp)
    participant MCP as McpClient (MCP SDK)

    User->>FS: 私聊发消息 / 群聊 @机器人
    FS->>Ch: WebSocket 推送消息事件
    Ch-->>FS: 立即 ACK (避免超时重推)
    Ch->>Ch: 写入 channel_inbound_message (幂等去重)
    alt 渠道未绑定 Agent 或 Agent 已禁用
        Ch->>FS: 回复友好提示 (已登记排队 / 满10条提示)
    else 已绑定可用 Agent
        Ch->>Sess: 投递标准 InboundMessage (状态置 QUEUED)
        Sess->>Sess: 按 sessionKey 入队等待串行执行
        Sess->>Ch: 创建流式卡片占位 (streaming_mode=true)
        Sess->>RT: 启动虚拟线程执行 AgentRun

        loop step = 1 .. max_steps
            RT->>LLM: 流式请求 (历史上下文 + 工具清单)
            LLM-->>RT: 思考/文本增量 & ToolCall 片段
            RT-->>Ch: 发射 AgentEvent (节流刷新飞书卡片)
            alt 需要调用工具
                RT-->>Ch: 发射 TOOL_CALL_START (展示工具进度)
                RT->>MCP: tools/call (带超时保护)
                MCP-->>RT: 返回结果 (超长按上限截断)
                RT-->>Ch: 发射 TOOL_CALL_RESULT
                RT->>RT: 追加 ASSISTANT(tool_calls) 与 TOOL 消息
            else 模型产出最终回复
                RT->>RT: 退出循环
            end
        end

        RT->>Sess: 落盘本轮消息、AgentRun 与 Inbox 完成状态
        RT-->>Ch: 发射 COMPLETED / ERROR
        Ch->>FS: 刷最终正文并 PATCH 关闭 streaming_mode=false
    end
```

---

## 5. 一期分阶段实施计划与演进路线

### 5.1 一期分阶段交付清单（MVP 拆分为 3 个阶段）

| 实施阶段 | 核心交付范围 | 阶段验收标准 |
| :--- | :--- | :--- |
| **阶段 1：工程骨架 + 模型网关 + 基础管理闭环** | 1. 初始化 `backend/`（Spring Boot 4.2.x + Java 25 + Maven + MyBatis 4.1.x 纯 XML + Flyway + OkHttp）与 `frontend/`（React + TypeScript + Vite）工程骨架及 `.gitignore`；<br>2. 编写 Flyway `V1__init.sql`（严格对齐 `docs/database-schema.md` 全部 10 张 V1 表）；<br>3. 实现 `common`（统一响应体、全局异常、AES-GCM `CryptoService` 凭据加解密与掩码脱敏）；<br>4. 实现 `gateway`（OkHttp 自研 `OPENAI` 兼容与 `ANTHROPIC` 流式客户端、ToolCall 增量聚合、连通性测试及 `MockWebServer` 离线单测）；<br>5. 实现后端 `Provider` / `Model` / `Agent` 基础 CRUD REST API（含 XML Mapper）；<br>6. 实现前端默认登录占位页（点击直接进入，无后端鉴权校验）+ 后台布局 + 厂商/模型/Agent 管理页面。 | `mvn test` 全部通过（含加解密与双协议 SSE 单测）；`npm run build` / `tsc --noEmit` 通过；本地启动后可通过前端页面完成“点击登录 → 新增厂商/模型/Agent → 测通真实或模拟模型连通性”。 |
| **阶段 2：远程 MCP + Agent Runtime + Web Playground** | 1. 实现 `mcp`（引入官方 `io.modelcontextprotocol.sdk:mcp` 封装远程 `STREAMABLE_HTTP` / `SSE` 客户端、`tools/list` 同步缓存、多 MCP 工具命名空间路由、`tools/call` 超时/取消与字符截断器）；<br>2. 实现 `session`（单机按 `session_key` 虚拟线程串行队列 `SessionDispatcher`、上下文加载与合法性切片修复、群聊发言人前缀拼装）；<br>3. 实现 `runtime`（`AgentExecutor` SPI + `NativeAgentExecutor` 核心 Loop、`sealed interface AgentEvent`、`max_steps` 与总超时熔断、`agent_run` 落盘）；<br>4. 实现后端 MCP 管理 / Agent-MCP 绑定 / `agent_run` 查询 / Playground SSE 接口；<br>5. 实现前端 MCP 管理页、Agent 绑定 MCP 配置、内置 Playground 实时流式调试页（含思考过程与工具调用明细）与运行记录页。 | `mvn test` 覆盖 Agent Loop 多步工具循环、`max_steps` 熔断、结果截断与 Session 串行队列单测；可通过 Web Playground 跑通“多轮上下文 + 远程 MCP 多步调用 + 流式渲染 + 中断取消”。 |
| **阶段 3：飞书渠道 + Channel Inbox 闭环** | 1. 实现 `channel` SPI、`channel_inbound_message` 收件箱入库幂等与 `PENDING_AGENT` 排队（10 条上限 / 24h 保鲜期）及 `ChannelInboxService.replay` 补跑机制；<br>2. 实现飞书 `oapi-sdk` WebSocket 长连接动态热启停、群聊 `@机器人` 过滤与发言人解析、CardKit 2.0 流式卡片（400ms 节流 + `finally` 关闭 `streaming_mode` + 失败降级普通消息）；<br>3. 实现后端渠道管理与收件箱积压查看/补跑/忽略 API；<br>4. 实现前端渠道管理页（配置飞书、动态启停、绑定/解绑 Agent、查看与处理积压消息）。 | 飞书私聊与群聊 `@机器人` 完整跑通流式卡片回复与工具进度展示；未绑定/禁用 Agent 时正确回复排队提示并在绑定/恢复后补跑积压消息。 |

### 5.2 长期演进路线

| 阶段 | 核心交付 | 明确不在本阶段范围 |
| :--- | :--- | :--- |
| **一期（MVP 闭环）** | 覆盖上方阶段 1 ~ 3 全部能力（单公司内部单机部署，前端占位登录、后端免鉴权） | 真实后台用户认证与 RBAC 权限；多租户隔离；企业微信/钉钉/Slack 适配器实现；外部 CLI 执行引擎（Claude Code CLI / Codex CLI）；本地 `stdio` MCP；Human-in-the-Loop 审批卡片；多 Agent 协作（Handoffs）；群聊静默旁听；多实例集群部署 |
| **二期（扩展与治理）** | 补齐真实后台管理员登录鉴权（新增 `admin_user`）；补充企微/钉钉/Slack 渠道（复用 `ChannelAdapter` SPI 与降级机制）；按需扩展 `CLAUDE_CODE_CLI` / `CODEX_CLI` 等外部 `AgentExecutor` 实现；MCP 大返回值专项治理（摘要/分片/临时存储引用）；上下文自动摘要压缩；Human-in-the-Loop 高危工具确认 | — |
| **三期（平台化升级）** | 渠道按路由规则分发多 Agent；多 Agent 协作编排；集群化部署（Redis 分布式会话锁 / MQ）；细粒度企业 RBAC 权限 | — |

---

## 6. 子专题详细设计索引

- [一期部署、发布检查与回滚](./deployment.md)
- 核心业务与业务规则：[business-rules.md](./business-rules.md)
- MySQL 表结构设计：[database-schema.md](./database-schema.md)
- Agent Runtime、事件流与单机会话调度：[design/agent-runtime.md](./design/agent-runtime.md)
- Model Gateway（OkHttp 自研 OpenAI / Anthropic 客户端）：[design/model-gateway.md](./design/model-gateway.md)
- 远程 MCP 接入（Streamable HTTP / SSE）与工具截断：[design/mcp-integration.md](./design/mcp-integration.md)
- Channel SPI 与飞书长连接/流式卡片设计：[design/channel-feishu.md](./design/channel-feishu.md)
