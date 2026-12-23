# AgentFoundry

[![CI](https://github.com/neobinary997/agent-foundry/actions/workflows/ci.yml/badge.svg)](https://github.com/neobinary997/agent-foundry/actions/workflows/ci.yml)

面向企业内部的单机多 Agent 平台。通过 Web 控制台配置模型、远程 MCP 工具和 Agent，在 Playground 调试对话，或连接飞书机器人。

> **管理端和 API 暂无真实鉴权。** 默认只监听本机。对外开放前须在入口配置访问控制、身份验证和 TLS。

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

在根目录 `.env` 填写四项配置，使用简单的 `KEY=value` 格式。数据库地址示例为 `jdbc:mysql://127.0.0.1:3306/agentfoundry?serverTimezone=UTC&characterEncoding=utf8`。主密钥使用 32 字节随机值的 Base64 编码，已有库必须沿用原密钥。避免在多个配置源重复定义同一项。

确认指向开发库，并检查已启用的渠道。启动会恢复收件箱处理并连接机器人，同一数据库只能运行一个实例。脚本默认关闭 Flyway。仅在已授权初始化或升级且有可恢复备份时使用 `make start MIGRATE=true`。

```sh
make start
make status
```

打开 [本地控制台](http://127.0.0.1:5173)，点击「登录进入管理后台」。Vite 将 `/api` 转发到 8080。前端支持热更新，修改 Java 后运行 `make restart`。使用 `make stop` 停止两个服务。启动日志在 `.run/`，分享前请脱敏。

## 开发与交付

| 命令 | 用途 |
| --- | --- |
| `make help` | 查看所有入口 |
| `make check` | Bash 语法检查与 TypeScript 严格检查 |
| `make test` | 静态检查和后端单元测试，无需真实模型或数据库 |
| `make build` | Maven verify、JAR 内容校验、前端类型检查与构建 |
| `make package` | 构建并生成 `release/agentfoundry-<版本>.tar.gz` 和 SHA-256，默认使用短提交号 |
| `make clean` | 清理构建和打包产物，保留依赖、日志和本地配置 |

容器部署使用 Docker Compose、Nginx 和已有 MySQL。可从源码运行 `make deploy VERSION=v1.0.0`，也可从 [Releases](https://github.com/neobinary997/agent-foundry/releases) 下载已构建的包。部署前请阅读[配置、升级及回滚说明](docs/deployment.md)。

## 项目文档

[架构](docs/architecture.md) · [业务规则](docs/business-rules.md) · [数据结构](docs/database-schema.md) · [贡献指南](CONTRIBUTING.md)
