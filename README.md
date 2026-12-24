# AgentFoundry

[![CI](https://github.com/neobinary997/agent-foundry/actions/workflows/ci.yml/badge.svg)](https://github.com/neobinary997/agent-foundry/actions/workflows/ci.yml)

面向企业内部的单机多 Agent 平台。由一个应用镜像在 8080 端口提供控制台和 API。对外开放前配置访问控制和 TLS，禁止绕过入口直连后端。

## 当前状态

- 在控制台配置 OpenAI 兼容或 Anthropic 对话模型，为 Agent 绑定[远程 MCP 服务](docs/design/mcp-integration.md)并限制可用工具。
- 使用 [OpenAI 兼容向量模型](docs/design/knowledge-base.md#模型管理)建立知识库。支持 TXT、Markdown、可提取文字的 PDF 和 DOCX，向量化前可[预览分片](docs/design/knowledge-base.md#分片策略与预览)。绑定 Agent 时选择[自动检索或工具检索](docs/design/knowledge-base.md#agent-检索模式)，在运行详情中查看检索状态与命中来源。
- 在 Playground 调试多轮对话、查看工具调用并请求停止生成。运行记录可按 Agent、来源、渠道和状态筛选。
- 管理员使用个人账号登录，Playground 对话及运行记录按用户隔离。超级管理员可管理账号和查询登录日志。
- 接入飞书私聊和群聊 @ 消息，通过流式卡片回复，在收件箱处理积压并核对送达结果。换绑后的上下文隔离见[飞书历史会话规则](docs/business-rules.md#飞书换绑后的历史会话)。

## 快速启动

使用 Docker Compose v2.20.2+ 和 GHCR 镜像，可选择自带 PostgreSQL 17（含 pgvector）或[外接 PostgreSQL 17](docs/deployment.md#选择数据库)（必须启用 pgvector）。升级前同步备份[原件与数据库](docs/deployment.md#知识库原件与备份)。支持 Linux AMD64 和 ARM64。

1. [获取部署文件](docs/deployment.md#获取部署文件)，按[数据库模式](docs/deployment.md#选择数据库)填写配置。
2. 核对[启动前检查](docs/deployment.md#启动前检查)和迁移授权，再按[Compose 启动步骤](docs/deployment.md#启动与升级)启动。
3. 打开[控制台](http://127.0.0.1:8080)，使用首位管理员账号登录并按提示改密，再按[部署清单](docs/deployment.md#开放入口前的检查)验证目标环境。

### 从源码构建镜像

按[本地运行](#本地运行)准备工具并执行 `make setup`，在仓库根目录运行 `make image`。生成的 `agent-foundry:local` 包含前端静态文件和后端 JAR，PostgreSQL 独立运行。

要使用本地镜像，在 [Compose 配置](docs/deployment.md#选择数据库)的 `.env` 中设置 `IMAGE_REPOSITORY=agent-foundry` 和 `VERSION=local`。按[启动步骤](docs/deployment.md#启动与升级)核对数据库和迁移，跳过拉取应用镜像。启动前先停止占用 8080 的开发服务，确保[只运行一个实例](docs/architecture.md#为什么只运行一个实例)。

## 本地运行

需要 macOS 或 Linux、Bash、Make、JDK 25、Maven 3.9+、Node.js 24+、npm、curl 和 ps。数据库可使用下面的 Docker 开发库，或按[外接数据库要求](docs/deployment.md#选择数据库)准备 PostgreSQL 17 专用库和普通应用账号。

`make setup` 会先运行 [`make doctor`](scripts/doctor.sh) 检查开发工具，再按[前端锁文件](frontend/package-lock.json)安装依赖并编译后端。请确保 Java、javac 和 Maven 都使用 JDK 25。

```sh
make setup
```

### Docker 开发库

首次创建时，在项目根目录准备权限为 `600` 的 `.run/postgres.env`，写入 `POSTGRES_DB=agentfoundry`、`DB_USERNAME=dev`，另用两个独立随机密码设置 `POSTGRES_PASSWORD` 和 `DB_PASSWORD`，每项一行。下面的命令只向本机开放端口，空卷启动时会[启用 pgvector 并创建应用账号](postgres-init.sql)。

```sh
docker run -d --name agent-foundry-dev-pg --env-file .run/postgres.env \
  -p 127.0.0.1:5432:5432 -v agent-foundry-dev-pg-data:/var/lib/postgresql/data \
  -v "$PWD/postgres-init.sql:/docker-entrypoint-initdb.d/10-init.sql:ro" pgvector/pgvector:pg17
```

以后用 `docker start agent-foundry-dev-pg` 启动已有容器。应用使用开发库的 `DB_PASSWORD`，管理员密码仅供数据库管理使用。

### 本地配置

`make start` 加载 `src/main/resources/application-local.yml`，保留系统环境变量支持。`.env` 仅供 Docker Compose 使用。在仓库根目录复制[本地配置模板](src/main/resources/application-local.yml.example)，已有文件不会被覆盖。

```sh
cp -n src/main/resources/application-local.yml.example src/main/resources/application-local.yml
chmod 600 src/main/resources/application-local.yml
```

1. 在 `spring.datasource` 下填写开发库的 `url`、`username`、`password`，分别对应 `DB_URL`、`DB_USERNAME`、`DB_PASSWORD`。若数据库在 Docker 中运行，使用映射到本机的端口。若某项由系统环境变量提供，删除本地 YAML 中的对应字段，让 [application.yml](src/main/resources/application.yml) 中的占位符生效。
2. 在启动终端或 IDE 的运行环境中设置 [`CRYPTO_KEY`](docs/deployment.md#连接与密钥配置)，已有数据库必须沿用原密钥。仅当账号表为空时，取消模板末尾两项的注释并填写[首位管理员凭据](docs/deployment.md#首位管理员初始化)，或设置同名环境变量。
3. 确认指向开发库且没有其他实例使用它。按[启动前检查](docs/deployment.md#启动前检查)核对迁移授权和外部连接。使用数据库副本时，另备[原件目录](docs/deployment.md#知识库原件与备份)，避免后台清理任务删除其他环境的文件。

下面两种方式任选其一。后端默认使用 8080，前端使用 5173，Vite 将 `/api` 转发到后端。启动后打开[本地控制台](http://127.0.0.1:5173)。若刚初始化了首位管理员，移除初始化凭据并重启后端，首次登录后按提示改密并重新登录。

### 分别启动

直接运行后端默认启用 Flyway。在 IDEA 的运行配置中设置环境变量 `SERVER_ADDRESS=127.0.0.1`，除获准执行建表或升级的启动外，设置 `SPRING_FLYWAY_ENABLED=false`，再运行 [Application](src/main/java/com/agentfoundry/Application.java)。如需与脚本相同的本地密码长度规则，在程序实参中添加 `--auth.local-development=true`。

在仓库根目录打开终端，启动前端。

```sh
cd frontend
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

修改 Java 后只需在 IDEA 中重新运行后端。分别启动时不要同时执行 `make start`。

### 使用脚本启动

`make start` 默认关闭 Flyway。获准在空库建表或升级时，首次启动使用 `make start MIGRATE=true`。

```sh
make start
make status
```

前端支持热更新，修改 Java 后运行 `make restart`。使用 `make stop` 停止脚本启动的两个服务。启动日志在 `.run/`，分享前请脱敏。

## 开发与维护

用 `make help` 查看命令。开发前查阅[当前迭代](docs/iterations/current.md)、[贡献指南](CONTRIBUTING.md)和[专题导航](AGENTS.md#按任务查阅)。设计取舍见[架构与规划](docs/architecture.md)和[决策记录](docs/decisions/README.md)。
