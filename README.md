# AgentFoundry

[![CI](https://github.com/neobinary997/agent-foundry/actions/workflows/ci.yml/badge.svg)](https://github.com/neobinary997/agent-foundry/actions/workflows/ci.yml)

面向企业内部的单机多 Agent 平台。通过 Web 控制台配置模型、远程 MCP 工具和 Agent，在 Playground 调试对话，或连接飞书机器人。

> **管理端和 API 暂无真实鉴权。** 默认只监听本机。对外开放前须在入口配置访问控制、身份验证和 TLS。

## 快速启动

部署只需 Docker Compose v2.20.2+、`compose.yaml` 和 `.env.example`。两个 GHCR 镜像均支持 Linux AMD64 和 ARM64。私有镜像需先用有包读取权限的账号登录 GHCR，配置文件可从仓库下载，详见[部署指南](docs/deployment.md)。

```sh
cp -n .env.example .env
chmod 600 .env
```

- **自带 MySQL 8.4**：保留 `COMPOSE_PROFILES=mysql` 和默认连接地址，填写非 root 账号、独立的数据库用户密码、root 密码和加密主密钥。
- **外接 MySQL 8.x**：清空 `COMPOSE_PROFILES` 和 `MYSQL_ROOT_PASSWORD`，填写容器可访问的 JDBC 地址、数据库账号、密码和主密钥。

新库需先获准初始化，再将 `MIGRATE=true` 用于首次启动。已有库沿用原密钥，默认关闭迁移。

```sh
docker compose up -d --wait
```

打开 [控制台](http://127.0.0.1:8081)。需要固定版本时，将 `VERSION=latest` 换成已发布的 `sha-完整提交号` 或版本标签。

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

本地开发只需在根目录 `.env` 填写四个 `AGENTFOUNDRY_` 变量。将模板中的容器地址改为开发库地址，例如 `jdbc:mysql://127.0.0.1:3306/agentfoundry?serverTimezone=UTC&characterEncoding=utf8`。主密钥使用 32 字节随机值的 Base64 编码，已有库必须沿用原密钥。避免在多个配置源重复定义同一项。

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
| `make deploy` / `make upgrade` | 从 GHCR 拉取前后端并等待就绪，无需编译 |
| `make rollback VERSION=v1.0.0` | 拉取指定旧版本，关闭迁移后切换 |
| `make clean` | 清理构建产物，保留依赖、日志和本地配置 |

## 项目文档

[架构](docs/architecture.md) · [业务规则](docs/business-rules.md) · [数据结构](docs/database-schema.md) · [贡献指南](CONTRIBUTING.md)
