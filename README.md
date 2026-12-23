# AgentFoundry

[![CI](https://github.com/neobinary997/agent-foundry/actions/workflows/ci.yml/badge.svg)](https://github.com/neobinary997/agent-foundry/actions/workflows/ci.yml)

面向企业内部的单机多 Agent 平台。通过 Web 控制台配置模型、远程 MCP 工具和 Agent，在 Playground 调试对话，或连接飞书机器人。

> **后端已要求登录，需配套支持账号密码的控制台。** 旧版占位登录无法访问业务 API。用户隔离完成前保持入口关闭，对外开放前须配置访问控制、身份验证和 TLS。

## 当前状态

一期 MVP 的三个阶段均已实现。

- 在控制台配置 OpenAI 兼容或 Anthropic 模型，为 Agent 绑定远程 MCP 服务并限制可用工具。
- 在 Playground 调试多轮对话、查看工具调用并请求停止生成。运行记录可按 Agent、来源、渠道和状态筛选。
- 接入飞书私聊和群聊 @ 消息，通过流式卡片回复，在收件箱处理积压并核对送达结果。换绑后的上下文隔离见[飞书历史会话规则](docs/business-rules.md#飞书换绑后的历史会话)。

具体版本上线前，按[部署检查清单](docs/deployment.md#开放入口前的检查)验证目标环境。

## 快速启动

使用 Docker Compose v2.20.2+ 和 GHCR 镜像，可选择自带 MySQL 8.4 或外接 MySQL 8.x。支持 Linux AMD64 和 ARM64。

1. [获取部署文件](docs/deployment.md#获取部署文件)，按[数据库模式](docs/deployment.md#选择数据库)填写配置。
2. 核对[启动前检查](docs/deployment.md#启动前检查)和迁移授权，再按[Compose 启动步骤](docs/deployment.md#启动与升级)启动。
3. 打开[控制台](http://127.0.0.1:8081)，验证运行记录可正常加载。

## 本地运行

需要 macOS 或 Linux、Bash、Make、JDK 25、Maven 3.9+、Node.js 24+、npm 和一个专用 MySQL 8.x 数据库。

```sh
make doctor
make setup
```

已有 `backend/src/main/resources/application-local.yml` 的开发者可以直接沿用。首次配置时执行以下命令。

```sh
cp -n .env.example .env
chmod 600 .env
```

在根目录 `.env` 填写数据库地址、账号、密码和加密主密钥。将模板中的容器地址改为开发库地址，例如 `jdbc:mysql://127.0.0.1:3306/agentfoundry?serverTimezone=UTC&characterEncoding=utf8`。主密钥使用 32 字节随机值的 Base64 编码，已有库必须沿用原密钥。避免在多个配置源重复定义同一项。

新装或从一期升级时，按[首位管理员初始化](docs/deployment.md#首位管理员初始化)另行设置 `AGENTFOUNDRY_INITIAL_ADMIN_USERNAME` 和 `AGENTFOUNDRY_INITIAL_ADMIN_PASSWORD`。本地脚本把根目录 `.env` 作为 Spring Properties 加载，值无需加引号。初始化成功后移除这两项并执行 `make restart`。此步骤只创建账号，管理 API 仍须由入口保护。

确认指向开发库，并检查已启用的渠道。启动会恢复收件箱处理并连接机器人，同一数据库只能运行一个实例。脚本默认关闭 Flyway。仅在已授权初始化或升级且有可恢复备份时使用 `make start MIGRATE=true`。

```sh
make start
make status
```

使用配套版本时，打开 [本地控制台](http://127.0.0.1:5173)，首次登录后按提示修改密码并重新登录。Vite 将 `/api` 转发到 8080。前端支持热更新，修改 Java 后运行 `make restart`。使用 `make stop` 停止两个服务。启动日志在 `.run/`，分享前请脱敏。

## 开发与维护

开发任务在 [GitHub Issues](https://github.com/neobinary997/agent-foundry/issues) 追踪。查看[迭代看板](https://github.com/users/neobinary997/projects/1/views/1)、[待开发任务](https://github.com/users/neobinary997/projects/1/views/2)和[版本规划](https://github.com/users/neobinary997/projects/1/views/3)。首次参与请从[开发协作](docs/workflow/development.md)开始。

`make help` 列出可用命令。按任务查阅[工程约定与专题导航](AGENTS.md#按任务查阅)、[架构与规划](docs/architecture.md)、[贡献指南](CONTRIBUTING.md)或[部署与回滚](docs/deployment.md)。
