# 单机部署与回滚

前后端使用同一版本。先做[启动前检查](#启动前检查)，再按 [Docker Compose](#docker-compose-单机部署) 或 [JAR 与 Nginx](#手动部署) 启动。完成[入口检查](#开放入口前的检查)前只允许本机访问。

## 启动前检查

1. **升级先停旧实例。** 暂停新请求，等待在途任务结束，记录版本、渠道状态和未处理消息。保留旧配置、前后端产物和一致的数据库备份。同一数据库或机器人只允许[一个实例](architecture.md#为什么只运行一个实例)运行。
2. **核对目标库。** 对照 `flyway_schema_history` 和[迁移脚本](../src/main/resources/db/migration/)。建表或升级前取得迁移授权并验证备份可恢复。校验失败时暂停，勿直接执行 `clean`、`repair` 或手改业务表。
3. **核对外部连接。** 检查模型、MCP 和[飞书配置](design/channel-feishu.md#应用配置)。容器内的 `127.0.0.1` 指容器自身。即使关闭迁移，启动也会处理收件箱、连接已启用渠道并[补跑积压](business-rules.md#积压与补跑)。用副本演练前先隔离真实服务。

### 连接与密钥配置

旧版升级时去掉环境变量开头的项目名和下划线，保留原值。同步更新 Compose 的 `.env`、服务管理器和启动参数。自定义 YAML 中将 `auth`、`crypto`、`http`、`channel` 移到顶层，例如 `crypto.master-key`。新版本只读取新键名。

`.env` 仅供 Docker Compose 使用，按[模板](../.env.example)填写并将权限设为 `600`。手动部署时通过服务管理器注入环境变量。本地开发使用 `src/main/resources/application-local.yml` 和系统环境变量，详见[本地运行](../README.md#本地运行)。凭据不得出现在命令行、前端构建变量或发布记录里。

- `DB_URL` 指向专用 MySQL 库。`DB_USERNAME`、`DB_PASSWORD` 使用专用账号和密码，核对业务读写权限和获批迁移所需权限。
- `CRYPTO_KEY` 使用 32 字节随机密钥的 Base64 编码，独立备份并记录版本。**同一数据库必须沿用原密钥**，否则历史模型、MCP 和渠道凭据无法解密。

### 首位管理员初始化

确认已执行或本次获准执行 [V2 迁移](database-schema.md#v2-升级与归属)。仅当 `sys_user` 为空时配置 `INITIAL_ADMIN_USERNAME` 和 `INITIAL_ADMIN_PASSWORD`。使用合规的[账号名](design/console-auth.md#用户管理与日志查询)和独立的[随机密码](business-rules.md#账号与登录失效)，缺失或无效会导致启动失败。

首次启动成功后移除这两项并重启后端。使用首位超级管理员账号登录，按提示改密后重新登录。已有账号时更改初始化配置不能重置密码或恢复账号。

### 登录有效期

后端与 Compose 可通过 `AUTH_IDLE_TIMEOUT` 和 `AUTH_MAX_LIFETIME` 分别配置空闲时间和最长有效期。使用带单位的时长，例如 `30m`、`8h`，最短 1 秒。默认值和续期规则见[账号与登录失效](business-rules.md#账号与登录失效)。修改后需重启后端并重新登录。

## Docker Compose 单机部署

需要 Docker Engine 和 Compose v2.20.2+。前后端从 GHCR 拉取，支持 Linux AMD64 和 ARM64。仅 Nginx 绑定主机 `127.0.0.1:8081`。项目名固定为 `agentfoundry`，每台主机默认一套实例。

### 获取部署文件

在空目录下载与镜像配套的 [compose.yaml](../compose.yaml) 和 [.env.example](../.env.example)。以下示例使用 GitHub CLI，固定版本时将 `ref` 换成对应 Git 标签或完整提交号。私有包需另行[登录 GHCR](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)，不要把令牌写进应用配置。

```sh
set -eu
umask 077
ref=main
for file in compose.yaml .env.example; do
  gh api -H 'Accept: application/vnd.github.raw+json' \
    "repos/neobinary997/agent-foundry/contents/$file?ref=$ref" > "$file"
done
cp -n .env.example .env
chmod 600 .env
```

### 选择数据库

在 `.env` 中填写[连接与密钥配置](#连接与密钥配置)，账号表为空时还需[初始化首位管理员](#首位管理员初始化)。不要分享 `docker compose config` 展开的配置，检查时用 `--quiet`。

| 配置 | 自带 MySQL | 外接 MySQL |
| --- | --- | --- |
| `COMPOSE_PROFILES` | `mysql` | 留空 |
| `MYSQL_ROOT_PASSWORD` | 独立强密码，仅传入 MySQL 容器 | 留空 |
| `DB_URL` | 保留模板中的 `mysql:3306/agentfoundry` | 容器可访问的已有专用库 JDBC 地址 |
| 数据库账号及密码 | 填写非 root 用户和独立密码，空卷首次启动时创建 | 填写已授权的数据库用户和密码 |

自带 MySQL 不映射宿主机端口。修改环境变量不会重置已有卷的密码。**不要执行 `docker compose down -v`**，它会移除数据卷。切换模式前先停止旧实例、核对备份和密钥，切换配置不会复制数据。

### 启动与升级

在 `.env` 中将 `VERSION` 固定为已发布的 `sha-完整提交号` 或版本标签。首次体验可用 `latest`。先确认 `MIGRATE=false`，检查配置并拉取两个应用镜像。

```sh
docker compose config --quiet
docker compose pull backend frontend
```

- **需要建表或升级表结构**　完成[启动前检查](#启动前检查)后，执行 `MIGRATE=true docker compose up -d --wait`。成功后移除首位管理员配置，按下方命令重建容器，关闭自动迁移。
- **无需迁移**　直接执行下方命令。若本次创建了首位管理员，移除初始化配置后再执行一次。

```sh
docker compose up -d --wait
docker compose ps
```

打开[控制台](http://127.0.0.1:8081/channels)并完成[入口检查](#开放入口前的检查)。停止服务用 `docker compose stop`。源码目录的 `make deploy` 和 `make upgrade` 会按当前配置[拉取镜像并启动](../scripts/deploy.sh)。

## 手动部署

### 构建与分发

在干净工作区按[开发环境要求](../README.md#本地运行)准备工具，从仓库根目录执行。构建机器不要放真实凭据。

```sh
set -eu
git rev-parse HEAD
make setup
make build
```

构建包含 [JAR 内容检查](../scripts/check-jar.sh)。失败时停止发布。记录提交号和产物校验值，保留上一版。只分发 `target/backend-*.jar` 和 `frontend/dist/` 下的静态文件。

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

参考[容器版 Nginx 配置](../deploy/nginx.conf)。手动部署时将 `dist/` 内容放到静态根目录，移除 Docker 专用的 `resolver` 和 `set $upstream`，改用本机上游。以下配置放入 `http` 块，调整路径后用 `nginx -t` 验证再加载。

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

两种部署方式都要求控制台和 API 同源。各级代理保留浏览器的 `Host`（含端口）、`Origin` 和 `/api/` 前缀，关闭 SSE 缓冲，超时覆盖最长无输出时段。后端不采信客户端转发头。

入口终止 TLS、后端使用 HTTP 时，设置 `SERVER_SERVLET_SESSION_COOKIE_SECURE=true` 并仅开放 HTTPS。后端据此核对来源并设置安全 Cookie。本机 HTTP 开发保留默认值。

## 开放入口前的检查

从部署机检查前端子路由和探针正文。仅为 `GET /api/health/ready` 开放匿名健康检查，避免放行整个路径前缀。应用未就绪或数据库连接失败时应返回 `503 NOT_READY`。

```sh
set -eu
test "$(curl -fsS --max-time 10 http://127.0.0.1:8081/api/health/ready)" = READY
curl -fsS --max-time 10 -o /dev/null -w '%{http_code} %{content_type}\n' \
  http://127.0.0.1:8081/channels
```

子路由应返回 200 和 HTML。探针不查业务表，仍须从实际入口登录并确认运行记录可读。核对 Cookie 的 `HttpOnly`、`SameSite=Lax` 及 HTTPS 下的 `Secure`，不要记录 Cookie 内容。

| 检查 | 通过条件与异常处理 |
| --- | --- |
| 访问控制 | 配置 TLS 和入口限制。匿名请求不能访问业务 API，不能绕过代理直连后端 |
| 账号与隔离 | 验证首次改密、失败限流与恢复、跨端撤销。对照[权限矩阵](business-rules.md#控制台认证与权限)验证两种角色，两个账号应看不到彼此的 Playground 对话和运行，无法相互取消任务 |
| 模型与 Playground | 使用授权测试模型完成一次对话。确认长回答逐段出现、停止后可查终态。解密失败先核对密钥，一次性输出先查代理缓冲 |
| MCP | 同步工具并执行一次只读调用。断连后先核对远端结果，避免重复执行 |
| 飞书 | 专用测试渠道应为 `CONNECTED`。核对私聊、群聊 @、[换绑隔离](business-rules.md#飞书换绑后的历史会话)和实际送达。仅在无其他待办的测试渠道验证补跑。[运行成功但发送失败](design/channel-feishu.md#发送失败与排查)时勿直接重跑 |

## 回滚

1. 关闭入口并停止新进程。记录版本、时间、请求 ID、Run ID 和收件箱状态，排除凭据、消息正文和完整请求头。
2. **切换应用不会回退数据库。** 核对[旧版兼容性](database-schema.md#v2-升级与归属)。旧版缺少认证时保持入口关闭。若不兼容，先评估新增数据和已发生的外部操作，经授权后按备份恢复方案处理，勿直接覆盖现库。
3. 恢复原密钥、配套配置并关闭迁移。Compose 恢复旧版文件，在 `.env` 固定旧版 `VERSION` 和 `MIGRATE=false`，按[启动步骤](#启动与升级)执行。源码目录也可用 `make rollback VERSION=v1.0.0`，命令行覆盖只对当次有效。手动部署切回同一版本的静态文件和 [JAR](#启动后端)。
4. 确认仅旧实例运行，重复[入口检查](#开放入口前的检查)。核对中断任务的外部结果与积压处理情况，确认无重复操作后再开放入口。
