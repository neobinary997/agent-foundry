# 单机部署与回滚

前后端使用同一版本。先做[启动前检查](#启动前检查)，再按 [Docker Compose](#docker-compose-单机部署) 或 [JAR 与静态文件](#手动部署) 启动。完成[入口检查](#开放入口前的检查)前只允许本机访问。

## 启动前检查

1. **升级先停旧实例。** 暂停新请求，等待在途任务结束，记录版本、渠道状态和未处理消息。保留旧配置、前后端产物和[数据库与原件的一致备份](#知识库原件与备份)。同一数据库或机器人只允许[一个实例](architecture.md#为什么只运行一个实例)运行。
2. **核对目标库。** 新部署使用[独立的 PostgreSQL 空库](#选择数据库)。升级时对照 `flyway_schema_history` 和[迁移脚本](../src/main/resources/db/postgresql/)。建表或升级前取得迁移授权，已有数据先验证备份可恢复。校验失败时暂停，勿直接执行 `clean`、`repair` 或手改业务表。
3. **核对外部连接和原件目录。** 检查模型、MCP 和[飞书配置](design/channel-feishu.md#应用配置)。容器内的 `127.0.0.1` 指容器自身。关闭 Flyway 只跳过表结构迁移。启动后仍会连接已启用渠道、[处理积压](business-rules.md#积压与补跑)，并[恢复知识库后台任务](architecture.md#为什么只运行一个实例)，可能再次调用向量模型或删除待清理的原件。用副本演练前先隔离真实服务和原件目录。

### 连接与密钥配置

`.env` 仅供 Docker Compose 使用，按[模板](../.env.example)填写并将权限设为 `600`。应用容器接收的变量以 [Compose 配置](../compose.yaml)中 `backend.environment` 为准。手动部署时通过服务管理器注入环境变量。本地开发见[本地运行](../README.md#本地运行)。凭据不得出现在命令行、前端构建变量或发布记录里。

- `DB_URL` 指向已创建的 PostgreSQL 17 专用库。`DB_USERNAME`、`DB_PASSWORD` 使用[普通应用账号](#选择数据库)及独立密码。
- `CRYPTO_KEY` 使用 32 字节随机密钥的 Base64 编码，独立备份并记录版本。**同一数据库必须沿用原密钥**，否则历史厂商、MCP 和渠道凭据无法解密。[就绪探针](#开放入口前的检查)不验证密钥，恢复后需用已保存的凭据测试连接。
- [模型准入](design/agent-runtime.md#步数与超时)使用 `MODEL_MAX_ACTIVE` 和 `MODEL_MAX_WAITING` 设置每个模型端点的并发及等待上限。按厂商配额调整，持续排队时同时检查上游延迟和限流。
- 本机隔离验证须从类路径排除 `application-local.yml`，显式指定临时库 JDBC 地址并核对连接目标。仅覆盖 `DB_URL` 仍可能被本地数据源配置覆盖。

### 首位管理员初始化

仅当 `sys_user` 为空时配置 `INITIAL_ADMIN_USERNAME` 和 `INITIAL_ADMIN_PASSWORD`。使用合规的[账号名](design/console-auth.md#用户管理与日志查询)和独立的[随机密码](business-rules.md#账号与登录失效)，缺失或无效会导致启动失败。

首次启动成功后移除这两项并重启后端。使用首位超级管理员账号登录，按提示改密后重新登录。已有账号时更改初始化配置不能重置密码或恢复账号。

### 登录有效期

后端与 Compose 可通过 `AUTH_IDLE_TIMEOUT` 和 `AUTH_MAX_LIFETIME` 分别配置空闲时间和最长有效期。使用带单位的时长，例如 `30m`、`8h`，最短 1 秒。默认值和续期规则见[账号与登录失效](business-rules.md#账号与登录失效)。修改后需重启后端并重新登录。

## Docker Compose 单机部署

需要 Docker Engine 和 Compose v2.20.2+。应用从 GHCR 拉取单个镜像，支持 Linux AMD64 和 ARM64。后端服务 `backend` 通过 `127.0.0.1:8080:8080` 提供页面和 API。项目名固定为 `agentfoundry`，每台主机默认一套实例。

### 获取部署文件

在空目录下载与镜像配套的 [compose.yaml](../compose.yaml)、[postgres-init.sql](../postgres-init.sql) 和 [.env.example](../.env.example)。以下示例使用 GitHub CLI，固定版本时将 `ref` 换成对应 Git 标签或完整提交号。私有包需另行[登录 GHCR](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)，不要把令牌写进应用配置。

```sh
set -eu
umask 077
ref=main
for file in compose.yaml postgres-init.sql .env.example; do
  gh api -H 'Accept: application/vnd.github.raw+json' \
    "repos/neobinary997/agent-foundry/contents/$file?ref=$ref" > "$file"
done
chmod 644 postgres-init.sql
cp -n .env.example .env
chmod 600 .env
```

### 选择数据库

在 `.env` 中填写[连接与密钥配置](#连接与密钥配置)，账号表为空时还需[初始化首位管理员](#首位管理员初始化)。不要分享 `docker compose config` 展开的配置，检查时用 `--quiet`。

| 配置 | 自带 PostgreSQL | 外接 PostgreSQL |
| --- | --- | --- |
| `COMPOSE_PROFILES` | `postgres` | 留空 |
| `POSTGRES_PASSWORD` | 数据库管理员 `postgres` 的独立强密码，仅传入数据库容器 | 留空 |
| `DB_URL` | 保留模板中的 `jdbc:postgresql://postgres:5432/agentfoundry` | 容器可访问的已有专用库 JDBC 地址 |
| `DB_USERNAME`、`DB_PASSWORD` | 使用未占用的角色名和独立密码，空卷首次启动时创建 | 填写已授权的应用账号和密码 |

**自带库**使用 `pgvector/pgvector:pg17`，不映射宿主机端口。空卷首次启动时，[初始化脚本](../postgres-init.sql)启用 `vector` 扩展并配置普通应用角色。修改环境变量不会重置已有卷的密码。**不要执行 `docker compose down -v`**，它会移除数据卷。切换模式前先停止旧实例、核对备份和密钥，切换配置不会复制数据。

**外接库**由数据库管理员创建专用库和普通登录角色。应用通过该角色在 `public` 中执行 Flyway 迁移和读写业务表，需授予该模式的 `USAGE`、`CREATE` 权限。由管理员在升级前安装 pgvector，参照[初始化脚本](../postgres-init.sql)在 `extensions` 中启用 `vector`，授予角色该模式的 `USAGE` 权限并设置 `search_path` 为 `public, extensions`。应用在迁移前检查向量类型及距离计算能力，关闭 Flyway 时也会检查。检查失败将阻止启动，应用账号不负责安装扩展。

### 知识库原件与备份

- [Compose](../compose.yaml) 使用独立的 `uploads` 卷挂载到 `/app/data/uploads`，两种数据库模式均需保留。直接运行 JAR 时默认目录为工作目录下的 `data/uploads`，可通过 `STORAGE_DIRECTORY` 指定固定绝对路径。升级更换发布目录时保持原路径。仅应用账号应能读写，不能放在 `public/` 中。
- 暂停写入并停止应用，配套备份数据库、原件目录和主密钥，主密钥单独保管。记录对应的应用和迁移版本。仅恢复数据库会丢失重新解析所需的原件。
- 恢复演练时挂载原件副本，核对目录权限和密钥。[应用镜像](../Dockerfile)以 `10001:10001` 运行。启动后检查文档及分片，使用允许的测试模型重新处理样例并验证召回。

### 启动与升级

在 `.env` 中将 `VERSION` 固定为已发布的 `sha-完整提交号` 或版本标签。首次体验可用 `latest`。先确认 `MIGRATE=false`，检查配置并拉取应用镜像。

```sh
docker compose config --quiet
docker compose pull backend
```

- **需要建表或升级表结构**　完成[启动前检查](#启动前检查)后，执行 `MIGRATE=true docker compose up -d --wait`。成功后移除首位管理员配置，按下方命令重建容器，关闭自动迁移。
- **无需迁移**　直接执行下方命令。若本次创建了首位管理员，移除初始化配置后再执行一次。

```sh
docker compose up -d --wait
docker compose ps
```

打开[控制台](http://127.0.0.1:8080)并完成[入口检查](#开放入口前的检查)。停止服务用 `docker compose stop`。源码目录的 `make deploy` 和 `make upgrade` 会按当前配置[拉取镜像并启动](../scripts/deploy.sh)。

## 手动部署

### 构建与分发

在干净工作区按[开发环境要求](../README.md#本地运行)准备工具，从仓库根目录执行。构建机器不要放真实凭据。

```sh
set -eu
git rev-parse HEAD
make setup
make build
```

构建包含 [JAR 内容检查](../scripts/check-jar.sh)。失败时停止发布。记录提交号和产物校验值，保留上一版。分发 `target/backend-*.jar` 和 `frontend/dist/` 下的静态文件，将后者内容放入运行工作目录的 `public/`。

### 启动后端

**直接运行 JAR 默认启用 Flyway。** 无需迁移时，先通过服务管理器设置 `SPRING_FLYWAY_ENABLED=false`。在只含一个发布 JAR 的目录中执行。

```sh
set -eu
: "${DB_URL:?缺少数据库地址}"
: "${DB_USERNAME:?缺少数据库账号}"
: "${DB_PASSWORD:?缺少数据库密码}"
: "${CRYPTO_KEY:?缺少主密钥}"
exec java -jar backend-*.jar --server.address=127.0.0.1 --server.port=8080
```

### 托管静态页面与流式接口

[静态页面配置](../src/main/java/com/agentfoundry/config/ConsoleWebConfig.java)仅在启动时检测到工作目录下的 `public/index.html` 才生效。Spring Boot 在同一端口提供控制台、`/assets/` 和 `/api/`。发布时确保页面与 JAR 版本一致。

生产入口可在应用前终止 TLS。代理须保留浏览器的 `Host`（含端口）、`Origin` 和 `/api/` 前缀，关闭 SSE 缓冲，超时覆盖最长无输出时段。后端不采信客户端转发头。

入口终止 TLS、后端使用 HTTP 时，设置 `SERVER_SERVLET_SESSION_COOKIE_SECURE=true` 并仅开放 HTTPS。后端据此核对来源并设置安全 Cookie。本机 HTTP 开发保留默认值。

## 开放入口前的检查

从部署机检查前端子路由和探针正文。仅为 `GET /api/health/ready` 开放匿名健康检查，避免放行整个路径前缀。应用未就绪或数据库连接失败时应返回 `503 NOT_READY`。

```sh
set -eu
test "$(curl -fsS --max-time 10 http://127.0.0.1:8080/api/health/ready)" = READY
curl -fsS --max-time 10 -o /dev/null -w '%{http_code} %{content_type}\n' \
  http://127.0.0.1:8080/channels
```

子路由应返回 200 和 HTML。[就绪探针](../src/main/java/com/agentfoundry/health/ReadinessController.java)检查应用状态和数据库连接，不查业务表。[镜像健康检查](../deploy/healthcheck.sh)还检查首页是否包含前端挂载节点。仍须从实际入口登录并确认运行记录可读。核对 Cookie 的 `HttpOnly`、`SameSite=Lax` 及 HTTPS 下的 `Secure`，不要记录 Cookie 内容。

| 检查 | 通过条件与异常处理 |
| --- | --- |
| 访问控制 | 配置 TLS 和入口限制。匿名请求不能访问业务 API，不能绕过代理直连后端 |
| 账号与隔离 | 验证首次改密、失败限流与恢复、跨端撤销。对照[权限矩阵](business-rules.md#控制台认证与权限)验证两种角色，两个账号应看不到彼此的 Playground 对话和运行，无法相互取消任务 |
| 模型与 Playground | 使用授权测试模型完成一次对话。确认长回答逐段出现、停止后可查终态。解密失败先核对密钥，一次性输出先查代理缓冲 |
| 知识库入库 | 使用无敏感信息的样例完成分片预览、上传和检索测试。检查代理是否允许[应用支持的文件和请求大小](../src/main/resources/application.yml)，为表单字段留出空间 |
| Agent 检索 | 确认受众后绑定测试 Agent，按[检索模式](design/knowledge-base.md#agent-检索模式)在 Playground 与飞书核对回答、引用和[运行详情](../frontend/src/components/run-detail-dialog.tsx)。自动模式核对首次推理前的检索。工具模式用需要查资料的问题验证实际调用和命中来源，模型直接回答时应显示「未调用检索工具」 |
| MCP | 同步工具并执行一次只读调用。断连后先核对远端结果，避免重复执行 |
| 飞书 | 专用测试渠道应为 `CONNECTED`。核对私聊、群聊 @、[换绑隔离](business-rules.md#飞书换绑后的历史会话)和实际送达。仅在无其他待办的测试渠道验证补跑。[运行成功但发送失败](design/channel-feishu.md#发送失败与排查)时勿直接重跑 |

## 回滚

1. 关闭入口并停止新进程。记录版本、时间、请求 ID、Run ID 和收件箱状态，排除凭据、消息正文和完整请求头。
2. **切换应用不会回退数据库或原件目录。** 对照两版[迁移脚本](../src/main/resources/db/postgresql/)确认旧版能否读取现有数据。若不兼容，先评估新增数据和已发生的外部操作，经授权后按[一致备份](#知识库原件与备份)恢复，勿直接覆盖现库或原件。
3. 恢复原密钥、配套配置并关闭迁移。Compose 跨版本回滚使用旧版配套文件和镜像标签，在 `.env` 固定旧版 `VERSION` 和 `MIGRATE=false`，按对应版本的启动步骤执行。源码目录也可用 `make rollback VERSION=v1.0.0`，命令行覆盖只对当次有效。手动部署切回同一版本的静态文件和 [JAR](#启动后端)。
4. 确认仅旧实例运行，重复[入口检查](#开放入口前的检查)。核对中断任务的外部结果与积压处理情况，确认无重复操作后再开放入口。
