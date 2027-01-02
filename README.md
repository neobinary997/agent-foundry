# AgentFoundry

**AgentFoundry 是一个自托管平台，让企业用现有的业务系统和内部文档搭建、管理多个 AI 助手（Agent）。**

你可以让客服助手和物流助手共用一个模型和一份售后手册，只给物流助手开放运单查询。团队在同一个控制台配置权限、查看运行记录，新增助手时无需重复开发会话管理和飞书接入。

[适合谁](#适合谁) · [核心能力](#核心能力) · [快速启动](#快速启动) · [本地运行](#本地运行) · [文档导航](#文档导航)

## 可以搭建哪些助手

### 物流异常复核

> 承运商说地址不完整，客户却说已经补过地址。这单该怎么处理？

1. **物流服务**按固定规则去重、筛出异常订单，通过只读 MCP 工具提供查询。
2. **Agent** 按技能（Skill）中的核查步骤查询运单轨迹和客服记录，在报告中列出两条证据，标明冲突。
3. **运营人员**复核地址，在原业务系统里决定是否重新派送。

此场景仅用合成数据做过[本地验证](scripts/logistics-gate.md)。物流服务和查询工具需自行提供。

### 内部知识问答

把售后手册导入[知识库](docs/design/knowledge-base.md)。客服问「拆封后还能退货吗」时，助手可以检索相关条款，管理员能在运行详情中核对来源。

### 飞书周报助手

把周报模板和填写规则做成[共享技能](docs/design/skills.md#新建与导入)，绑定到接入[飞书](docs/design/channel-feishu.md)的 Agent。同事可以私聊机器人，发送 `/weekly-report` 和工作记录生成草稿。也可以在群里 @ 机器人，注意[同群成员共享上下文](docs/business-rules.md#消息触发与会话隔离)。

## 适合谁

- **想在内网自托管的中小团队**可以用一个应用实例和一个数据库起步，集中管理多个助手的工具权限，核对回答依据、排查耗时较长的调用。
- **已有业务系统的 Java 后端团队**可以把订单查询等能力封装成远程 MCP 工具，业务规则继续由原服务执行。也可以[扩展模型和工具](docs/design/agent-runtime.md#扩展模型与工具)。

**适用边界**　项目仍在开发中，面向[单家企业、单实例部署](docs/architecture.md#为什么只运行一个实例)。暂不支持多实例高可用、多租户隔离、可视化流程编排或多个 Agent 自动协作。

平台没有内置工具调用审批，不适合让 Agent 自主退款或修改订单。建议先接入只读工具，写操作留在原系统授权和确认。

## 核心能力

| 能力 | 在控制台里可以做什么 |
| --- | --- |
| Agent | 选择 [OpenAI 兼容或 Anthropic 对话模型](docs/design/agent-runtime.md#模型协议适配)，设置提示词、[步数和超时](docs/design/agent-runtime.md#步数与超时)。 |
| 资料 | 为[知识库](docs/design/knowledge-base.md#agent-检索模式)配置 OpenAI 兼容向量模型，选择自动或按需检索。支持 TXT、Markdown 及可提取文本的 PDF 和 DOCX。 |
| 技能 | 导入或编写[技能包](docs/design/skills.md)，由模型按需加载或用户手动指定。包内脚本不会执行。 |
| 工具 | 同步[远程 MCP 工具](docs/design/mcp-integration.md#工具权限)，为每个 Agent 设置工具白名单。 |
| 调试 | 在 [Playground](docs/design/agent-runtime.md#playground-历史与运行记录) 查看流式回答或停止生成。在运行详情中查看工具调用、检索来源、耗时和 Token 用量。 |
| 权限 | [管理员共享业务配置](docs/business-rules.md#控制台认证与权限)，Playground 对话及其运行记录仅本人可见。用户管理和登录日志仅对超级管理员开放。 |

## 快速启动

准备 Docker、Compose v2.20.2+ 和对话模型的服务地址与 API Key。应用镜像内含控制台和后端，PostgreSQL 17（含 pgvector）可用 Compose 自带的实例或[外接专用库](docs/deployment.md#选择数据库)。

以下步骤用于首次部署。升级已有实例前，先停旧实例并[备份数据库、知识库原件和主密钥](docs/deployment.md#知识库原件与备份)。

1. [获取部署文件](docs/deployment.md#获取部署文件)，按[数据库模式](docs/deployment.md#选择数据库)填写 `.env`，配置[主密钥](docs/deployment.md#连接与密钥配置)和[首位管理员](docs/deployment.md#首位管理员初始化)。
2. 完成[启动前检查](docs/deployment.md#启动前检查)，确认建表或迁移授权，按[启动与升级](docs/deployment.md#启动与升级)拉取镜像并启动。初始化成功后移除首位管理员凭据，关闭自动迁移并重建应用容器。
3. 打开本机控制台 `http://127.0.0.1:8080`，按提示修改密码并重新登录。

### 试用第一个助手

1. 在「模型管理」添加厂商和对话模型，启用并测试连接。
2. 在「Agent 管理」新建「工作小结」并启用，选择该模型，系统提示词填「把工作记录整理成一句进展和一项待办」。先不用接入知识库、技能、MCP 或飞书。
3. 在「Playground」选择「工作小结」，发送「今天核对了退货单，明天联系承运商」。收到回复后，在「运行记录」核对这次运行的状态、耗时和 Token 用量。

> 自托管时也要确认数据去向。提问、文档内容和工具结果可能发往配置的模型服务。开放访问前，请[配置 TLS 和访问控制](docs/deployment.md#开放入口前的检查)，禁止绕过反向代理直连后端。

## 本地运行

开发环境需要 macOS 或 Linux、Bash、Make、JDK 25、Maven 3.9+、Node.js 24+、npm、curl 和 ps。

<details>
<summary>配置开发库，使用 IDE 或脚本启动前后端</summary>

数据库可使用下方 Docker 开发库，或按[外接数据库要求](docs/deployment.md#选择数据库)准备 PostgreSQL 17 专用库与应用账号。

执行 `make setup` 会运行[环境检查](scripts/doctor.sh)、安装前端依赖并编译后端。请确保 `java`、`javac` 与 `mvn` 均指向 JDK 25。

```sh
make setup
```

### Docker 开发库

首次创建时，在仓库根目录执行 `mkdir -p .run`，准备权限为 `600` 的 `.run/postgres.env`，写入 `POSTGRES_DB=agentfoundry`、`DB_USERNAME=dev`，并分别用两个独立随机密码设置 `POSTGRES_PASSWORD` 和 `DB_PASSWORD`（每项一行）。容器仅监听本机回环地址，首次空卷启动会自动[启用 pgvector 并创建应用账号](postgres-init.sql)。

```sh
docker run -d --name agent-foundry-dev-pg --env-file .run/postgres.env \
  -p 127.0.0.1:5432:5432 -v agent-foundry-dev-pg-data:/var/lib/postgresql/data \
  -v "$PWD/postgres-init.sql:/docker-entrypoint-initdb.d/10-init.sql:ro" pgvector/pgvector:pg17
```

后续用 `docker start agent-foundry-dev-pg` 启动，用 `docker stop agent-foundry-dev-pg` 停止。应用连接使用 `DB_PASSWORD`，管理员密码仅用于运维管理。

### 本地配置

`make start` 读取 `src/main/resources/application-local.yml` 并兼容系统环境变量（`.env` 仅供 Docker Compose 使用）。先复制[本地配置模板](src/main/resources/application-local.yml.example)。

```sh
cp -n src/main/resources/application-local.yml.example src/main/resources/application-local.yml
chmod 600 src/main/resources/application-local.yml
```

1. 在 `spring.datasource` 下填写开发库的 `url`、`username`、`password`（分别对应 `DB_URL`、`DB_USERNAME`、`DB_PASSWORD`）。若改由环境变量注入，删除 YAML 中对应字段即可回退到 [application.yml](src/main/resources/application.yml) 的占位符。
2. 在运行终端或 IDE 环境变量中设置 [`CRYPTO_KEY`](docs/deployment.md#连接与密钥配置)（已有数据库必须沿用原密钥）。仅当账号表为空时，填写模板末尾的[首位管理员凭据](docs/deployment.md#首位管理员初始化)或设置同名环境变量。
3. 确认指向开发库且无其他实例共享该库，按[启动前检查](docs/deployment.md#启动前检查)核对迁移授权。

以下两种启动方式任选其一（后端默认 `8080`，前端开发服 `5173` 并代理 `/api` 到后端）。启动后打开 `http://127.0.0.1:5173`。初始化首位管理员后请移除初始化凭据并重启后端，首次登录按提示改密。

### 方式一：IDE 后端 + 前端开发服（推荐调试）

直接运行 [Application](src/main/java/com/agentfoundry/Application.java) 默认启用 Flyway。建议在 IDE 运行配置中设置环境变量 `SERVER_ADDRESS=127.0.0.1`（非建表/升级启动时可设 `SPRING_FLYWAY_ENABLED=false`），需要与脚本一致的本地密码长度规则时添加启动参数 `--auth.local-development=true`。

前端在仓库根目录另开终端启动。

```sh
cd frontend
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

> 分别启动时请勿同时运行 `make start`。

### 方式二：脚本一键启动

`make start` 默认关闭 Flyway。空库建表或升级时，把下方第一条命令换为 `make start MIGRATE=true`。

```sh
make start
make status
```

前端支持热更新，修改 Java 后执行 `make restart`，停止服务执行 `make stop`。日志输出在 `.run/`，对外分享前请先脱敏。

</details>

<details>
<summary>在本地构建并运行 Docker 镜像</summary>

### 从源码构建镜像

按[本地运行](#本地运行)准备环境并执行 `make setup`，随后在仓库根目录运行 `make image`，构建包含前端静态资源与后端 JAR 的本地镜像 `agent-foundry:local`（PostgreSQL 独立运行）。

使用本地镜像时，在 [Compose 配置](docs/deployment.md#选择数据库)的 `.env` 中设置 `IMAGE_REPOSITORY=agent-foundry` 和 `VERSION=local`，跳过镜像拉取直接按[启动与升级](docs/deployment.md#启动与升级)启动。启动前先停止占用 8080 端口的开发服务，确保[只运行一个实例](docs/architecture.md#为什么只运行一个实例)。

</details>

## 文档导航

- **接入与运行**　[飞书机器人](docs/design/channel-feishu.md#应用配置) · [知识库与 RAG](docs/design/knowledge-base.md) · [Agent Skills](docs/design/skills.md) · [远程 MCP](docs/design/mcp-integration.md) · [会话与执行](docs/design/agent-runtime.md)
- **运维与安全**　[部署与回滚](docs/deployment.md) · [控制台认证](docs/design/console-auth.md) · [权限与会话隔离](docs/business-rules.md)
- **参与开发**　[贡献指南](CONTRIBUTING.md) · [常用命令](Makefile) · [当前迭代](docs/iterations/current.md)

### 架构与技术栈

后端采用 [Java 25 和 Spring Boot](pom.xml)，在同一端口提供 [React 控制台](frontend/package.json)和 API。业务数据和向量共用 PostgreSQL，上传原件单独持久化。详见[架构图与模块边界](docs/architecture.md#模块边界)、[代码地图](docs/code-map.md)和[架构决策](docs/decisions/README.md)。
