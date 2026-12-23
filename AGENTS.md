# AGENTS.md

本文件定义 **AgentFoundry** 项目的核心工程规范、架构边界与协作约定。任何开发者或 AI 编程助手在修改代码、新增模块或调整数据库前，必须先阅读并遵守本文件以及 `docs/` 目录下的设计文档。

---

## 1. 项目定位与技术栈基线

**AgentFoundry** 是一个面向企业内部的多 Agent 管理与运行平台（单机单体部署），通过 Web 管理端统一配置大模型厂商/模型、远程 MCP 工具、Agent 实例与外部办公 IM 渠道（一期为飞书 + 内置 Web Playground），驱动 Agent 自主执行多步工具调用循环并流式反馈结果。

| 层级 | 技术栈约定 |
| :--- | :--- |
| 后端语言与运行时 | **Java 25 LTS**（优先使用虚拟线程、`record`、`sealed interface`、模式匹配等现代特性） |
| 后端框架 | **Spring Boot 4.x**（最新稳定版，如 `4.2.1`） |
| 构建工具 | **Apache Maven**（`groupId: com.agentfoundry`，`artifactId: agentfoundry-backend`，根包名 `com.agentfoundry`） |
| 数据访问层 | **MyBatis**（`mybatis-spring-boot-starter` `4.1.x` 适配 Spring Boot 4），**所有 SQL 必须写在 XML 文件中，严禁使用注解形式写 SQL** |
| LLM 协议客户端 | **OkHttp**（`okhttp` + `okhttp-sse`），自研轻量级大模型流式协议客户端，**不引入重型 Agent 黑盒框架** |
| 远程 MCP 客户端 | MCP 官方纯协议 SDK **`io.modelcontextprotocol.sdk:mcp`**（`2.2.x`，原生对齐 Jackson 3 + JDK `HttpClient`，支持 `STREAMABLE_HTTP` / `SSE`，不引入 `spring-ai` starter） |
| 飞书接入 | 飞书官方 `oapi-sdk`（WebSocket 长连接 + CardKit 2.0 流式卡片） |
| 数据库与迁移 | **MySQL 8.x** + **Flyway**（禁止手改生产/开发库表结构而不写迁移脚本） |
| 前端管理端 | **React + TypeScript + Vite**（默认开发端口 `5173`，代理 `/api` 至后端 `8080`；界面风格与组件规范遵循项目内 `.agents/skills/saas-ui/SKILL.md`） |
| 一期后台鉴权 | **一期不做真实后台鉴权校验**：后端管理接口暂不引入 Spring Security / 鉴权拦截；前端仅提供默认登录占位页，点击登录直接进入管理后台 |

---

## 2. 推荐仓库目录结构

```text
AgentFoundry/
├── AGENTS.md                   # 项目总规范（本文件）
├── .agents/skills/saas-ui/     # 项目内置前端 SaaS 控制台 UI 规范与模板 Skill
├── docs/                       # 架构、业务规则、数据库与子模块设计文档
│   ├── architecture.md         # 整体架构设计总览
│   ├── business-rules.md       # 核心业务与业务规则
│   ├── database-schema.md      # MySQL 表结构设计
│   └── design/                 # 各子系统详细技术设计
│       ├── agent-runtime.md    # Agent Loop、事件流与单机会话串行调度
│       ├── model-gateway.md    # 自研 OkHttp LLM 客户端（OpenAI / Anthropic）
│       ├── mcp-integration.md  # 远程 MCP（Streamable HTTP / SSE）接入设计
│       └── channel-feishu.md   # Channel SPI 与飞书长连接/流式卡片设计
├── backend/                    # Spring Boot 4 + Maven 后端工程 (默认端口 8080)
│   ├── pom.xml
│   └── src/main/
│       ├── java/com/agentfoundry/
│       │   ├── common/         # 统一响应、错误码、AES-GCM 加解密、基础工具
│       │   ├── config/         # Spring / OkHttp / 虚拟线程 / MyBatis / JSON 等配置
│       │   ├── admin/          # Web 管理端 REST API（Provider/Model/MCP/Agent/Channel/Inbox/Run）
│       │   ├── playground/     # Web 在线调试通道（SSE）
│       │   ├── channel/        # Channel SPI + Channel Inbox 收件箱 + 飞书适配器 + 节流与降级器
│       │   ├── session/        # Session 路由、单机串行执行器、上下文读写
│       │   ├── runtime/        # AgentExecutor SPI + NativeAgentExecutor、AgentEvent、超时与步数熔断
│       │   ├── gateway/        # 自研 LLM 协议层（OpenAI Compatible / Anthropic）
│       │   ├── mcp/            # 远程 MCP 客户端（Streamable HTTP / SSE）与工具截断
│       │   └── persistence/    # Entity 与 MyBatis Mapper 接口（严禁写注解 SQL）
│       └── resources/
│           ├── application.yml
│           ├── db/migration/   # Flyway SQL 迁移脚本 (V1__init.sql ...)
│           └── mapper/         # MyBatis XML Mapper 文件（所有 SQL 统一维护在此）
└── frontend/                   # React + TypeScript + Vite Web 管理端与 Playground (默认端口 5173)
```

---

## 3. 架构红线（严禁违反）

1. **严格单向分层，禁止反向依赖**
   - `channel` / `playground` 只能向 `session` 投递标准化的 `InboundMessage` 并消费 `AgentEvent`，**严禁**直接调用 `gateway` 或 `mcp`。
   - `runtime` 核心引擎必须保持与具体 IM 无关，**严禁**在 `runtime`、`session`、`gateway`、`mcp` 中引入任何飞书（`com.lark.*`）或其他具体 IM SDK 的类。
   - `gateway` 只负责与大模型 HTTP/SSE 通信并输出统一流式事件，**严禁**在其中混入 Agent 循环或数据库读写逻辑。
2. **禁止在 IM 回调线程中同步执行 Agent Loop**
   - 所有外部 IM 入站事件必须先做幂等校验并立即 ACK，随后投递给对应 `SessionKey` 的单机串行队列在虚拟线程中异步执行。
3. **凭据与密钥安全红线**
   - `llm_provider.api_key`、`mcp_server.auth_headers`、`channel.config_json` 中的密钥（如 `appSecret`）**必须使用 AES-GCM 加密后落库**，主加密密钥通过环境变量注入，严禁硬编码或提交进仓库。
   - 所有管理端查询接口返回凭据字段时**必须脱敏**（例如仅返回掩码或 `hasApiKey: true`），编辑接口未传新密钥时保留原密文。
   - 日志、异常堆栈、`agent_run` 追踪表及前端响应中**严禁打印明文 API Key、Secret、Authorization Header**。
4. **运行兜底与防雪崩**
   - 所有 Agent Loop 必须强制校验 `max_steps`、单次工具调用超时与单次运行总超时，严禁无上限 `while (true)`。
   - MCP 工具返回结果在拼入模型上下文前，必须经过截断器处理并保留截断说明。
   - 飞书流式卡片更新必须经过节流器（默认 300~500ms 合并刷新），且任何正常结束或异常分支都必须在 `finally` 中关闭 `streaming_mode`。

---

## 4. 编码与工程规范

### 后端（Java 25 + Spring Boot 4）
- **不可变数据载体优先**：DTO、事件对象（`AgentEvent`）、内部消息模型优先使用 Java `record` 与 `sealed interface` 建模，避免臃肿的贫血 getter/setter。
- **异步与并发**：使用 Java 25 虚拟线程执行 I/O 密集型任务；同一个 `sessionKey` 内严格串行，不同 `sessionKey` 间并发执行。
- **HTTP 与 MCP 客户端生命周期**：Model Gateway 全局复用配置好连接池与超时的 `OkHttpClient` Bean（可通过 `newBuilder()` 为单次请求覆盖 readTimeout），禁止每次请求 `new OkHttpClient()`；MCP 模块基于官方 `io.modelcontextprotocol.sdk:mcp` 与 JDK `HttpClient` 统一管理客户端生命周期，配置变更、禁用或停机时及时调用 `closeGracefully()` 释放连接。
- **统一响应与异常**：
  - 管理端 REST API 统一返回结构（`code` / `message` / `data` / `requestId`），使用 `@RestControllerAdvice` 统一处理业务异常和参数校验异常。
  - 严禁吞异常（空的 `catch` 块）；工具调用失败应转化为结构化的 `ToolResult(isError=true, content=...)` 返回给模型，由模型决定重试或向用户解释，而不是直接崩掉整个进程。
- **数据库、MyBatis 与迁移**：
  - 所有表结构变更必须通过 `backend/src/main/resources/db/migration/V{n}__{desc}.sql` 提交 Flyway 迁移脚本。
  - **MyBatis 纯 XML 约束**：所有 SQL 语句必须编写在 `backend/src/main/resources/mapper/*.xml` 中，**严禁**在 Java Mapper 接口中使用 `@Select`、`@Insert`、`@Update`、`@Delete`、`@SelectProvider` 等注解形式编写 SQL；严禁使用 `${...}` 拼接外部输入防止 SQL 注入（一律使用 `#{...}`）。
  - 所有时间字段统一使用 `DATETIME(3)`（推荐服务端与数据库统一使用 UTC 存储、前端按本地时区展示）。
  - 不要在业务表间建难以维护的数据库物理外键约束（在应用层保证引用完整性，通过普通索引优化查询）。
  - 本地开发数据库配置通过环境变量或被 `.gitignore` 忽略的 `application-local.yml` 覆盖，仓库内 `application.yml` 仅保留本地开发占位默认值。本地开发阶段可直接使用本机测试专用 MySQL 实例并创建 `agentfoundry` 数据库供 Flyway 迁移与验证（严禁在 Git 仓库中提交真实凭据）。

### 前端（React + TypeScript）
- 启用 TypeScript 严格模式（`strict: true`），禁止滥用 `any`。
- **界面规范与组件风格**：开发或修改管理后台与 Playground 界面前，必须先阅读项目内置的 `.agents/skills/saas-ui/SKILL.md` 及对应页面模式文档（如 `layout.md`、`data-list.md`、`form.md`、`workspace.md`、`visual-system.md`），采用紧凑 SaaS 控制台风格（Tailwind CSS 4 + shadcn/ui base-nova 规范，保持项目既定的 React + TypeScript + Vite 构建栈）。
- API 请求层与页面组件分离；Playground 的 SSE 消费逻辑封装为独立 Hook，正确处理中断（`AbortController`）、错误态与流式渲染性能。
- 密钥类输入框编辑时默认留空并提示“留空则保持不变”，不回填明文。
- 一期登录页仅作为前端默认占位页面，点击登录直接放行进入管理后台，不做真实后端鉴权校验。

---

## 5. 新会话开工阅读指引

开启新会话执行具体开发阶段前，请按以下顺序快速阅读上下文文档：
1. 本文件（`AGENTS.md`）：确认技术栈版本、目录结构、MyBatis XML 与安全红线；
2. `docs/architecture.md`：了解整体分层与当前所处阶段的交付清单（阶段 1 / 阶段 2 / 阶段 3）；
3. `docs/business-rules.md` 与 `docs/database-schema.md`：对齐核心业务规则与 V1 建表 DDL；
4. 按当前任务按需阅读 `docs/design/` 下对应的子模块详细设计。

---

## 6. 文档同步与变更纪律

1. **文档先于/同步于代码**：
   - 调整表结构时，必须同步更新 `docs/database-schema.md` 与 Flyway SQL。
   - 修改核心业务规则（如会话 Key 规则、并发策略、触发条件）时，必须同步更新 `docs/business-rules.md`。
   - 新增模块、新协议或新 IM 渠道时，必须同步更新 `docs/architecture.md` 及对应 `docs/design/*.md`。
2. **最小改动原则**：只修改当前任务相关代码，不顺手重构无关模块。
3. **验证先于交付**：
   - 后端改动必须通过 `mvn test` 验证；核心逻辑（协议 SSE 解析、ToolCall 增量拼接、Session 串行队列、Agent Loop 步数熔断、结果截断、凭据加解密）必须补充单元测试（可使用 OkHttp `MockWebServer` 模拟流式响应，不依赖真实外网 API）。
   - 前端改动必须通过类型检查与构建（`npm run build` / `tsc --noEmit`）。
4. **Git 规范**：
   - 禁止提交 `.env`、`application-local.yml` 或任何真实密钥文件。
   - Commit Message 采用简洁语义化格式：`feat:`、`fix:`、`docs:`、`refactor:`、`test:`、`chore:`。
