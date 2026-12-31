<div align="center">

# AgentFoundry

**面向企业内部的单机多 Agent 控制面与运行时平台**

单镜像交付控制台与后端 API · 仅依赖 PostgreSQL 17（pgvector）· 原生 Agent Loop · 远程 MCP · 内置 RAG · 飞书流式卡片

[![CI](https://github.com/neobinary997/agent-foundry/actions/workflows/ci.yml/badge.svg)](https://github.com/neobinary997/agent-foundry/actions/workflows/ci.yml)
![Java 25](https://img.shields.io/badge/Java-25-ED8B00?logo=openjdk&logoColor=white)
![Spring Boot 4.1](https://img.shields.io/badge/Spring%20Boot-4.1-6DB33F?logo=springboot&logoColor=white)
![React 19](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![PostgreSQL 17 + pgvector](https://img.shields.io/badge/PostgreSQL-17%20%2B%20pgvector-4169E1?logo=postgresql&logoColor=white)
![MCP SDK 2.2](https://img.shields.io/badge/MCP-Java%20SDK%202.2-111827)

[核心能力](#核心能力) · [架构与技术栈](#架构与技术栈) · [快速启动](#快速启动) · [本地运行](#本地运行) · [文档导航](#文档导航)

</div>

---

AgentFoundry 将模型协议适配、知识库检索、远程 MCP 工具编排、IM 渠道接入与可视化调试控制台收拢在单一 Java 进程中，通过 8080 端口同时提供 Web 控制台与 API。无需引入 Redis、消息队列或独立向量数据库，适合中小团队以极低运维成本自托管内部多 Agent 服务。

> **安全提示**：平台面向单家企业内部部署，对外开放前须前置反向代理配置 TLS 与访问控制，禁止绕过入口直连后端。

## 核心能力

- **高可靠原生 Agent 运行时**
  - 同会话严格串行、跨会话基于 Java 25 虚拟线程并发；历史窗口按完整用户轮次加载，避免长工具链截断丢上下文。
  - 内置[上下文预算管理](docs/design/agent-runtime.md#会话与上下文)（软阈值内保前缀缓存、超限渐进式观测折叠 / 历史轮次裁剪 / 紧急收缩）、末步 `tool_choice = none` 优雅收尾、进展感知[循环护栏](docs/design/agent-runtime.md#步数与超时)、SSE 断流与输出截断检测，以及实时取消和剩余超时预算收紧。
- **模型协议适配与 Prompt Cache 遥测**
  - 统一适配 OpenAI 兼容与 Anthropic 协议，支持流式正文与思考过程（`reasoning_content` / `thinking`）、模型连通性测试（支持在途取消）及错误脱敏。
  - 原生解析 OpenAI / DashScope / DeepSeek / Anthropic 的 Prompt Cache 命中 Token，Anthropic 请求自动注入 `ephemeral` 缓存断点，在 Playground 实时展示每步耗时、Token 与缓存命中率。
- **[Agent Skills](docs/design/skills.md)**
  - 在控制台维护 SKILL.md 和资源，支持 ZIP 导入导出，多个 Agent 可以共享技能。模型按需加载，也可以在 Playground 或飞书使用 `/技能名` 手动指定。暂不执行包内脚本。
- **远程 MCP 工具编排**
  - 基于官方 MCP Java SDK 支持远程 `STREAMABLE_HTTP` 与 `SSE`，提供 Agent 级工具白名单与命名空间隔离、参数 JSON Schema 前置校验及结构化结果截断。
  - 发往模型的 Schema 自动精简元字段与冗长正则以降低每步固定 Token 开销（本地校验保留完整 Schema）；同一步内连续声明 `readOnlyHint = true` 的只读工具自动虚拟线程并发执行并按原序归集。详见[远程 MCP 设计](docs/design/mcp-integration.md)。
- **内置知识库与 RAG（pgvector）**
  - 业务表与向量索引共用 PostgreSQL 17（`pgvector`），支持 [OpenAI 兼容向量模型](docs/design/knowledge-base.md#模型管理)以及 TXT、Markdown、可提取文本的 PDF 与 DOCX。
  - 支持递归 / 固定长度[分片策略与入库前预览](docs/design/knowledge-base.md#分片策略与预览)，Agent 绑定知识库时可选[自动检索或工具检索](docs/design/knowledge-base.md#agent-检索模式)，运行详情完整回溯召回状态与命中来源。
- **飞书流式卡片与企业控制台**
  - 接入[飞书长连接](docs/design/channel-feishu.md)私聊与群聊 `@` 消息，入站先落库去重再异步调度，支持 CardKit 流式卡片节流更新、内部遥测脱敏与收件箱积压补跑。
  - 控制台采用服务端 Session、CSRF 防护与双角色权限（超级管理员 / 管理员），支持账号管理与登录审计；凭据统一 AES-GCM 加密存储、界面脱敏回显；Playground 会话与运行记录按用户严格隔离。

## 架构与技术栈

后端采用**按限界上下文竖切的模块化单体架构**（详见[架构决策 0003](docs/decisions/0003-bounded-context-modular-monolith.md) 与[代码地图](docs/code-map.md)）：各业务上下文独占数据表与包级私有 `@Mapper`，禁止跨上下文 SQL，跨模块协作通过公开目录、依赖倒置 SPI 或事务事件完成，全库依赖保持严格无环 DAG，并由 [ArchitectureBoundaryTest](src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java) 在测试期守护。

```mermaid
flowchart LR
    Feishu([飞书长连接]) --> Channel[channel / channel.feishu]
    Web([Web 控制台 / Playground]) --> Playground[playground]
    Channel --> Session[session 会话调度]
    Playground --> Session
    Session --> Assembly[assembly 上下文装配]
    Assembly --> Runtime[runtime Agent 执行内核]
    Assembly --> LLM[llm 模型绑定] --> Model[model 协议适配]
    Assembly -.-> Skill[skill 技能与资源]
    Assembly -.-> Knowledge[knowledge 知识库检索]
    Assembly -.-> MCP[mcp 远程工具路由]
    style Runtime stroke-width:2px
```

| 层面 | 核心技术 |
| --- | --- |
| **后端** | Java 25（Virtual Threads）、Spring Boot 4.1、Spring Security、MyBatis 4.1、Flyway、OkHttp SSE、MCP Java SDK 2.2、Feishu OAPI SDK |
| **前端** | React 19、TypeScript 5.8、Vite 6、Tailwind CSS v4、shadcn/ui（Base UI） |
| **存储与向量** | PostgreSQL 17 + `pgvector`（业务数据与向量共用单库，原件独立卷持久化） |
| **交付形态** | 单容器多架构镜像（Linux `amd64` / `arm64`），Spring Boot 同端口托管前端静态资源与 API |

## 快速启动

使用 Docker Compose v2.20.2+ 和 GHCR 镜像，可选择自带 PostgreSQL 17（含 `pgvector`）或[外接 PostgreSQL 17](docs/deployment.md#选择数据库)（须启用 `pgvector`）。升级前请同步备份[原件与数据库](docs/deployment.md#知识库原件与备份)。

1. [获取部署文件](docs/deployment.md#获取部署文件)，按[数据库模式](docs/deployment.md#选择数据库)填写 `.env` 配置。
2. 核对[启动前检查](docs/deployment.md#启动前检查)和迁移授权，按[启动与升级步骤](docs/deployment.md#启动与升级)拉起服务。
3. 访问控制台 `http://127.0.0.1:8080`，使用首位管理员账号登录并按提示修改密码，再按[开放入口前的检查](docs/deployment.md#开放入口前的检查)核验目标环境。

### 从源码构建镜像

按[本地运行](#本地运行)准备环境并执行 `make setup`，随后在仓库根目录运行 `make image` 即可构建包含前端静态资源与后端 JAR 的本地镜像 `agent-foundry:local`（PostgreSQL 独立运行）。

使用本地镜像时，在 [Compose 配置](docs/deployment.md#选择数据库)的 `.env` 中设置 `IMAGE_REPOSITORY=agent-foundry` 和 `VERSION=local`，跳过镜像拉取直接按[启动与升级](docs/deployment.md#启动与升级)启动。启动前先停止占用 8080 端口的开发服务，确保[只运行一个实例](docs/architecture.md#为什么只运行一个实例)。

## 本地运行

开发环境需要 macOS 或 Linux、Bash、Make、JDK 25、Maven 3.9+、Node.js 24+、npm、curl 和 ps。数据库可使用下方 Docker 开发库，或按[外接数据库要求](docs/deployment.md#选择数据库)准备 PostgreSQL 17 专用库与应用账号。

执行 `make setup` 会运行 [环境检查](scripts/doctor.sh)、安装前端依赖并编译后端（请确保 `java`、`javac` 与 `mvn` 均指向 JDK 25）：

```sh
make setup
```

### Docker 开发库

首次创建时，在仓库根目录准备权限为 `600` 的 `.run/postgres.env`，写入 `POSTGRES_DB=agentfoundry`、`DB_USERNAME=dev`，并分别用两个独立随机密码设置 `POSTGRES_PASSWORD` 和 `DB_PASSWORD`（每项一行）。容器仅监听本机回环地址，首次空卷启动会自动[启用 pgvector 并创建应用账号](postgres-init.sql)：

```sh
docker run -d --name agent-foundry-dev-pg --env-file .run/postgres.env \
  -p 127.0.0.1:5432:5432 -v agent-foundry-dev-pg-data:/var/lib/postgresql/data \
  -v "$PWD/postgres-init.sql:/docker-entrypoint-initdb.d/10-init.sql:ro" pgvector/pgvector:pg17
```

后续使用 `docker start agent-foundry-dev-pg` 启停即可。应用连接使用 `DB_PASSWORD`，管理员密码仅用于运维管理。

### 本地配置

`make start` 读取 `src/main/resources/application-local.yml` 并兼容系统环境变量（`.env` 仅供 Docker Compose 使用）。先复制[本地配置模板](src/main/resources/application-local.yml.example)：

```sh
cp -n src/main/resources/application-local.yml.example src/main/resources/application-local.yml
chmod 600 src/main/resources/application-local.yml
```

1. 在 `spring.datasource` 下填写开发库的 `url`、`username`、`password`（分别对应 `DB_URL`、`DB_USERNAME`、`DB_PASSWORD`）；若改由环境变量注入，删除 YAML 中对应字段即可回退到 [application.yml](src/main/resources/application.yml) 的占位符。
2. 在运行终端或 IDE 环境变量中设置 [`CRYPTO_KEY`](docs/deployment.md#连接与密钥配置)（已有数据库必须沿用原密钥）。仅当账号表为空时，填写模板末尾的[首位管理员凭据](docs/deployment.md#首位管理员初始化)或设置同名环境变量。
3. 确认指向开发库且无其他实例共享该库，按[启动前检查](docs/deployment.md#启动前检查)核对迁移授权。

以下两种启动方式任选其一（后端默认 `8080`，前端开发服 `5173` 并代理 `/api` 到后端）。启动后打开 `http://127.0.0.1:5173`；初始化首位管理员后请移除初始化凭据并重启后端，首次登录按提示改密。

### 方式一：IDE 后端 + 前端开发服（推荐调试）

直接运行 [Application](src/main/java/com/agentfoundry/Application.java) 默认启用 Flyway。建议在 IDE 运行配置中设置环境变量 `SERVER_ADDRESS=127.0.0.1`（非建表/升级启动时可设 `SPRING_FLYWAY_ENABLED=false`），需要与脚本一致的本地密码长度规则时添加启动参数 `--auth.local-development=true`。

前端在仓库根目录另开终端启动：

```sh
cd frontend
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

> 分别启动时请勿同时运行 `make start`。

### 方式二：脚本一键启动

`make start` 默认关闭 Flyway；空库建表或升级时使用 `make start MIGRATE=true`：

```sh
make start
make status
```

前端支持热更新，修改 Java 后执行 `make restart`，停止服务执行 `make stop`。日志输出在 `.run/`，对外分享前请先脱敏。

## 文档导航

| 主题 | 文档入口 |
| --- | --- |
| 架构与演进 | [架构总览](docs/architecture.md) · [代码地图](docs/code-map.md) · [架构决策记录（ADR）](docs/decisions/README.md) |
| 核心设计 | [会话调度与 Agent 运行时](docs/design/agent-runtime.md) · [知识库与 RAG](docs/design/knowledge-base.md) · [远程 MCP 与权限](docs/design/mcp-integration.md) · [飞书渠道接入](docs/design/channel-feishu.md) |
| 安全与规则 | [控制台认证契约](docs/design/console-auth.md) · [业务与权限规则](docs/business-rules.md) |
| 部署与协作 | [生产部署与回滚](docs/deployment.md) · [参与开发](CONTRIBUTING.md) · [当前迭代](docs/iterations/current.md) · [命令帮助（Makefile）](Makefile) |
