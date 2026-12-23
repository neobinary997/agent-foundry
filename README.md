# AgentFoundry

[![CI](https://github.com/neobinary997/agent-foundry/actions/workflows/ci.yml/badge.svg)](https://github.com/neobinary997/agent-foundry/actions/workflows/ci.yml)

面向企业内部的单机多 Agent 平台。控制台和 API 使用同源入口，部署时需配套更新前后端。对外开放前配置访问控制和 TLS，禁止绕过入口直连后端。

## 当前状态

- 在控制台配置 OpenAI 兼容或 Anthropic 模型，为 Agent 绑定远程 MCP 服务并限制可用工具。
- 在 Playground 调试多轮对话、查看工具调用并请求停止生成。运行记录可按 Agent、来源、渠道和状态筛选。
- 管理员使用个人账号登录，Playground 对话及运行记录按用户隔离。超级管理员可管理账号和查询登录日志。
- 接入飞书私聊和群聊 @ 消息，通过流式卡片回复，在收件箱处理积压并核对送达结果。换绑后的上下文隔离见[飞书历史会话规则](docs/business-rules.md#飞书换绑后的历史会话)。

## 快速启动

使用 Docker Compose v2.20.2+ 和 GHCR 镜像，可选择自带 MySQL 8.4 或外接 MySQL 8.x。支持 Linux AMD64 和 ARM64。

1. [获取部署文件](docs/deployment.md#获取部署文件)，按[数据库模式](docs/deployment.md#选择数据库)填写配置。
2. 核对[启动前检查](docs/deployment.md#启动前检查)和迁移授权，再按[Compose 启动步骤](docs/deployment.md#启动与升级)启动。
3. 打开[控制台](http://127.0.0.1:8081)，使用首位管理员账号登录并按提示改密，再按[部署清单](docs/deployment.md#开放入口前的检查)验证目标环境。

## 本地运行

需要 macOS 或 Linux、Bash、Make、JDK 25、Maven 3.9+、Node.js 24+、npm 和一个专用 MySQL 8.x 数据库。

```sh
make doctor
make setup
```

首次运行时在仓库根目录复制配置模板。已有配置可跳过复制。

```sh
cp -n .env.example .env
chmod 600 .env
```

1. 按[连接与密钥配置](docs/deployment.md#连接与密钥配置)填写 `.env`，把模板中的容器地址改为开发库地址，如 `jdbc:mysql://127.0.0.1:3306/agentfoundry?serverTimezone=UTC&characterEncoding=utf8`。脚本按 Spring Properties 读取，值无需加引号。避免与 `src/main/resources/application-local.yml` 重复配置。
2. 账号表为空时，设置[首位管理员](docs/deployment.md#首位管理员初始化)的账号和密码。
3. 确认指向开发库且没有其他实例使用它。启动会连接机器人并处理积压。默认关闭 Flyway，只有在初始化或升级已获授权且备份可恢复时，才用 `make start MIGRATE=true` 替代下面的启动命令。

```sh
make start
make status
```

若刚初始化了首位管理员，移除初始化账号和密码配置，执行 `make restart`。打开[本地控制台](http://127.0.0.1:5173)，首次登录后按提示修改密码并重新登录。Vite 将 `/api` 转发到 8080。前端支持热更新，修改 Java 后运行 `make restart`。使用 `make stop` 停止两个服务。启动日志在 `.run/`，分享前请脱敏。

## 开发与维护

用 `make help` 查看命令。开发前查阅[当前迭代](docs/iterations/current.md)、[贡献指南](CONTRIBUTING.md)和[专题导航](AGENTS.md#按任务查阅)。设计取舍见[架构与规划](docs/architecture.md)和[决策记录](docs/decisions/README.md)。
