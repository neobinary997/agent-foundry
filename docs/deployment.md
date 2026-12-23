# 单机部署与回滚

**登录接口需要配套的控制台版本。** 旧版占位登录无法访问要求 Session 的后端。示例仅监听本机。对外开放前在入口配置访问控制和 TLS，限制绕过入口直连后端。未完成隔离时保持入口关闭。

先核对[启动前检查](#启动前检查)，再选择 [Docker Compose](#docker-compose-单机部署) 或 [JAR 与 Nginx](#手动部署)。两种方式共用[上线检查](#开放入口前的检查)与[回滚步骤](#回滚)。

## 启动前检查

1. 核对数据库实例和 [迁移脚本](../backend/src/main/resources/db/migration/)。直接运行 JAR 默认启用 Flyway，脚本及 Compose 默认关闭。首次建表或升级前先取得迁移授权并验证备份可恢复。已有库需核对 `flyway_schema_history`，校验失败时暂停，不要盲目执行 clean、repair 或手改业务表。
2. 按启用的功能核对后端到模型服务、MCP 和飞书的网络连通性。MCP 配置中的 `127.0.0.1` 指后端所在网络环境。使用飞书时核对[应用配置](design/channel-feishu.md#应用配置)。
3. 升级时暂停新请求，检查运行记录与各渠道收件箱，等待在途任务结束。记录未处理消息和渠道启用状态。停止旧进程，保留一致的数据库备份、旧 JAR、静态目录和配置版本。不要用两个进程同时连接同一库或同一机器人。
4. 即使关闭 Flyway，启动也会写收件箱、连接已启用的渠道并触发[积压补跑](business-rules.md#积压与补跑)。用数据库副本演练前隔离真实外部服务。开发用的[仅接收模式](design/channel-feishu.md#应用配置)会忽略新消息，正常部署不要开启。

### 连接与密钥配置

Compose 使用权限为 `600` 的 `.env`，手动部署通过服务管理器的受保护配置注入下列变量。不要把值写入命令行、前端构建变量或发布记录。

| 变量 | 要求 |
| --- | --- |
| `AGENTFOUNDRY_DB_URL` | 指向已准备好的专用库，例如 `jdbc:mysql://<数据库主机>:3306/agentfoundry?serverTimezone=UTC&characterEncoding=utf8`。按目标环境配置数据库连接保护。 |
| `AGENTFOUNDRY_DB_USERNAME` | 专用账号。确认具备业务表读写和本次已批准的 Flyway 脚本所需权限。 |
| `AGENTFOUNDRY_DB_PASSWORD` | 由部署环境注入的数据库密码。 |
| `AGENTFOUNDRY_CRYPTO_KEY` | 推荐将 32 字节随机密钥编码为 Base64。独立备份并记录版本。升级、回滚、恢复同一数据库时沿用原密钥，否则历史模型、MCP 和渠道凭据无法解密。 |

### 首位管理员初始化

新装或从一期升级时，先确认已按授权流程执行 V2 迁移，或在同一次启动中获准执行迁移。仅当 `sys_user` 为空时，后端才需要以下两项。通过受保护的进程环境注入，或在本地和 Compose 的 `.env` 中填写。

| 变量 | 首次启动要求 |
| --- | --- |
| `AGENTFOUNDRY_INITIAL_ADMIN_USERNAME` | 符合[账号格式](design/console-auth.md#用户管理与日志查询)，规范化后同时作为初始显示名。 |
| `AGENTFOUNDRY_INITIAL_ADMIN_PASSWORD` | 使用独立的随机密码，遵循[密码规则](business-rules.md#账号与登录失效)。含特殊字符时注意配置文件的转义规则，优先通过进程环境注入。 |

缺失或无效时启动失败，根据报错中的变量名修正后重试。成功后首位账号为 `SUPER_ADMIN`，已标记首次登录须改密。移除两项配置并重启后端，Compose 使用 `docker compose up -d --wait` 重建容器。登录后按提示改密并重新登录。已有账号时调整这两项无法重置密码或恢复停用账号。

### 登录有效期

后端与 Compose 可通过 `AGENTFOUNDRY_AUTH_IDLE_TIMEOUT` 和 `AGENTFOUNDRY_AUTH_MAX_LIFETIME` 分别配置空闲时间和最长有效期。使用带单位的时长，例如 `30m`、`8h`，最短 1 秒。默认值和续期规则见[账号与登录失效](business-rules.md#账号与登录失效)。修改后需重启后端并重新登录。

## Docker Compose 单机部署

需要 Docker Engine 和 Compose v2.20.2+。前后端从 GHCR 拉取，支持 Linux AMD64 和 ARM64。仅 Nginx 绑定主机 `127.0.0.1:8081`。项目名固定为 `agentfoundry`，每台主机默认一套实例。

### 获取部署文件

在空目录保存同一版本的 [compose.yaml](../compose.yaml) 和 [.env.example](../.env.example)。私有仓库可用已登录的 GitHub CLI 下载。私有镜像还需使用对两个包有读取权限的账号执行 `docker login ghcr.io -u <GitHub用户名>`，按提示输入有 `read:packages` 权限的 classic PAT。不要把登录令牌填进应用配置。详见 [GHCR 身份验证](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)。

```sh
set -eu
umask 077
for file in compose.yaml .env.example; do
  gh api -H 'Accept: application/vnd.github.raw+json' \
    "repos/neobinary997/agent-foundry/contents/$file?ref=main" > "$file"
done
cp -n .env.example .env
chmod 600 .env
```

### 选择数据库

在 `.env` 中填写[连接与密钥配置](#连接与密钥配置)，首次启动还需[初始化首位管理员](#首位管理员初始化)。不要分享 `docker compose config` 展开的配置，检查时用 `--quiet`。

| 配置 | 自带 MySQL | 外接 MySQL |
| --- | --- | --- |
| `COMPOSE_PROFILES` | `mysql` | 留空 |
| `MYSQL_ROOT_PASSWORD` | 独立强密码，仅传入 MySQL 容器 | 留空 |
| `AGENTFOUNDRY_DB_URL` | 保留模板中的 `mysql:3306/agentfoundry` | 容器可访问的已有专用库 JDBC 地址 |
| 数据库账号及密码 | 填写非 root 用户和独立密码，空卷首次启动时创建 | 填写已授权的数据库用户和密码 |

自带模式使用 `mysql:8.4` 和命名卷 `mysql-data`，不映射数据库端口。修改环境变量不会重设已初始化卷中的密码。不要使用 `docker compose down -v`。外接模式不启动数据库，容器内的 `localhost` 指向容器自身。切换模式前先停旧实例并核对数据库、备份和密钥，切换配置不会复制数据。

### 启动与升级

默认 `MIGRATE=false`。新库初始化或从一期升级时，先按[启动前检查](#启动前检查)完成授权和备份，再执行 `MIGRATE=true docker compose up -d --wait`。迁移和初始化成功后，移除初始管理员配置，用 `MIGRATE=false docker compose up -d --wait` 重建后端关闭迁移。已有 V2 库升级时也须核对目标版本是否有待执行的迁移。

```sh
docker compose config --quiet
docker compose up -d --wait
docker compose ps
```

打开 `http://127.0.0.1:8081/channels`，按[上线检查清单](#开放入口前的检查)验证。停止服务用 `docker compose stop`。

- **升级**　先按[启动前检查](#启动前检查)停止旧实例并保留备份，记录旧版完整提交号和配置，将 `.env` 中的 `VERSION` 设为目标 `sha-完整提交号` 或 `v1.2.3` 等已发布标签。执行 `docker compose pull backend frontend`，需要迁移时按上面的授权步骤启动，完成后关闭迁移。首次体验可用 `latest`。
- 已有源码目录时，可用 `make deploy` 或 `make upgrade`。脚本沿用 Compose 的 `VERSION` 和 `MIGRATE` 配置，升级前确认目标版本和迁移开关。

## 手动部署

### 构建与分发

在干净工作区按[开发环境要求](../README.md#本地运行)准备工具，从仓库根目录执行。构建机器不要放真实凭据。

```sh
set -eu
git rev-parse HEAD
make setup
make build
```

构建包含 [JAR 内容检查](../scripts/check-jar.sh)。失败时停止发布。记录提交号和产物校验值，保留上一版。只分发 `backend/target/agentfoundry-backend-*.jar` 和 `frontend/dist/` 下的静态文件。

### 启动后端

直接运行 JAR 默认启用 Flyway。未经授权迁移时先通过服务管理器设置 `SPRING_FLYWAY_ENABLED=false`。

在仅含发布 JAR 的运行目录执行。以下检查只确认变量非空。启动成功仍需核对凭据解密和渠道连接。

```sh
set -eu
: "${AGENTFOUNDRY_DB_URL:?缺少数据库地址}"
: "${AGENTFOUNDRY_DB_USERNAME:?缺少数据库账号}"
: "${AGENTFOUNDRY_DB_PASSWORD:?缺少数据库密码}"
: "${AGENTFOUNDRY_CRYPTO_KEY:?缺少主密钥}"
exec java -jar agentfoundry-backend-*.jar --server.address=127.0.0.1 --server.port=8080
```

### 托管静态页面与流式接口

将 `dist/` 内的文件放到示例中的静态根目录。下面的 Nginx 配置放在 `http` 块内，按实际目录调整。先运行 `nginx -t`，通过后按环境流程加载。上游网关也需关闭 SSE 缓冲，空闲超时应覆盖最长无输出时段。

```nginx
server {
    listen 127.0.0.1:8081;
    server_name localhost;
    root /srv/agentfoundry/current/dist;

    location /api/ {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 3600s;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

控制台和 API 使用同一来源。各级代理保留浏览器的 `Host`（含非默认端口）、`Origin` 和 `/api/` 前缀，确保 `POST /api/playground/chat/stream` 到达后端。后端不采信客户端转发头。开发时通过 Vite 访问相对路径，发布时不使用 Vite。

入口终止 TLS、后端使用 HTTP 时，在后端或 Compose 设置 `SERVER_SERVLET_SESSION_COOKIE_SECURE=true`，仅开放 HTTPS 入口。后端据此按 HTTPS 核对来源并为会话 Cookie 设置 `Secure`。本机 HTTP 开发保持默认值。启动后从入口检查 `GET /api/auth/csrf` 的 Cookie 属性及登录结果，不记录 Cookie 和响应体。

## 开放入口前的检查

`GET /api/health/ready` 在应用接收流量且数据库连接有效时返回 `200 READY`，否则返回 `503 NOT_READY`。正文为纯文本，不查询业务表，不需要管理员凭据。启用鉴权时，健康检查只匿名放行这一方法和精确路径，禁止放行整个 `/api/health/**` 或管理 API。

数据库检查包含借用连接和验证连接。并发请求共享同一次在途检查，每个请求最多等待 1.5 秒，超时返回 503。应用未接收流量时直接返回 503，不借用连接。

本地脚本先直连后端 8080，再通过 Vite 5173 检查。Compose 在前端容器内通过 Nginx 8081 检查。两条代理路径都保留 `/api/` 前缀，单独检查首页并核对完整探针正文，防止误把前端回退页当作就绪响应。升级时将 Compose 文件与含探针的后端配套更新。

在部署机执行以下命令，预期探针为 200 纯文本，页面为 200 HTML。探针不验证业务表结构或权限，仍需在受保护的管理端确认运行记录实际加载成功。

```sh
set -eu
curl -fsS --max-time 10 -o /dev/null -w '%{http_code} %{content_type}\n' \
  http://127.0.0.1:8081/api/health/ready
curl -fsS --max-time 10 -o /dev/null -w '%{http_code} %{content_type}\n' \
  http://127.0.0.1:8081/channels
```

| 检查 | 通过条件与异常处理 |
| --- | --- |
| 访问控制 | 未授权访问无法进入管理页面或直接调用业务 API。若可绕过代理，保持入口关闭。 |
| 账号与隔离 | 首次登录须改密，改密后重新登录。普通管理员无法进入用户管理和登录日志页，超级管理员能管理账号和查询日志。两名用户分别创建 Playground 对话，确认列表、运行详情和取消操作隔离。 |
| 登录与会话 | 检查错误密码连续失败后的限流和到期恢复。修改密码、重置、停用或变更角色后，确认该用户旧登录失效。服务重启后重新登录。 |
| 数据库及配置 | 进程持续运行，迁移完成，管理端能读取配置。使用授权测试模型完成一次对话，解密失败先核对密钥版本。 |
| Playground | 刷新子路由可打开。长回答逐段出现，停止后可从运行记录核对结果。若一次性输出，检查各级代理缓冲与超时。 |
| MCP | 在授权的测试环境同步工具并执行一次只读调用。断连后写入结果可能未知，先核对远端，避免重复操作。 |
| 飞书 | 在专用测试渠道确认 `CONNECTED`。首次握手超过 45 秒进入 `ERROR` 时检查凭据、网络和事件订阅。私聊有回复，群聊不 @ 时静默，只 @ 指定机器人时仅该机器人回复。 |
| 收件箱 | 核对消息详情、关联 Run 和送达结果。Run 完成但收件箱失败时检查卡片和文本降级日志，勿直接重跑工具。仅在无其他待办的测试渠道验证解绑排队和重新绑定补跑。切换 Agent 时核对[会话历史隔离规则](./business-rules.md#飞书换绑后的历史会话)。 |

## 回滚

1. 关闭入口，停止新进程。记录版本、时间、请求 ID、Run ID 和收件箱状态，避免采集凭据、消息正文和完整请求头。
2. 核对旧版本与当前库的兼容性。切换应用不会回退数据库。若回退到不支持认证的版本，保持入口关闭并核对网络访问限制。若不兼容，先评估新增数据和外部操作，经授权后按备份恢复方案处理，不直接覆盖现库。
3. 恢复原密钥和对应版本的配置，关闭迁移。按部署方式切换应用。
   - **Compose**　恢复旧版 Compose 文件，将 `.env` 中的 `VERSION` 固定到旧标签或提交镜像，设置 `MIGRATE=false`，按[升级步骤](#启动与升级)拉取并启动。源码目录可用 `make rollback VERSION=v1.0.0`，命令行覆盖仅当次生效，仍需同步 `.env`。
   - **手动部署**　切回同一版本的旧 JAR 与静态目录，按[启动后端](#启动后端)操作。
4. 确认只有旧实例运行，重复[上线检查](#开放入口前的检查)。逐条核对中断任务的外部结果和积压处理情况，确认无重复操作后再开放入口。
