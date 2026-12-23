# 一期单机部署与回滚

适用于一个 Java 进程、一套静态页面和一个 MySQL 8.x 数据库。**一期后台登录仅为占位，管理 API 和 Playground 没有应用层鉴权。** 示例只监听本机。开放给其他管理员前，应在入口统一配置身份验证、访问控制和 TLS，并限制绕过入口直连后端。未完成访问隔离时停止发布。

## Docker Compose 单机部署

仅需 Docker Engine 和 Compose v2.20.2+。前后端从 GHCR 拉取，支持 Linux AMD64 和 ARM64。仅 Nginx 绑定主机 `127.0.0.1:8081`。项目名固定为 `agentfoundry`，每台主机默认一套实例。先阅读第 2 节的备份和停机要求。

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
```

### 选择数据库

在 `.env` 中填写第 2 节的四个变量。主密钥使用 32 字节随机值的 Base64 编码，安全保存并独立备份。不要分享 `docker compose config` 展开的配置，检查时用 `--quiet`。

| 配置 | 自带 MySQL | 外接 MySQL |
| --- | --- | --- |
| `COMPOSE_PROFILES` | `mysql` | 留空 |
| `MYSQL_ROOT_PASSWORD` | 独立强密码，仅传入 MySQL 容器 | 留空 |
| `AGENTFOUNDRY_DB_URL` | 保留模板中的 `mysql:3306/agentfoundry` | 容器可访问的已有专用库 JDBC 地址 |
| 数据库账号及密码 | 填写非 root 用户和独立密码，空卷首次启动时创建 | 填写已授权的数据库用户和密码 |

自带模式使用 `mysql:8.4` 和命名卷 `mysql-data`，不映射数据库端口。修改环境变量不会重设已初始化卷中的密码。不要使用 `docker compose down -v`。外接模式不启动数据库，容器内的 `localhost` 指向容器自身。切换模式前先停旧实例并核对数据库、备份和密钥，切换配置不会复制数据。

### 启动、升级和回滚

默认 `MIGRATE=false`。仅在新库初始化或升级已获授权、备份可恢复时，首次使用 `MIGRATE=true docker compose up -d --wait`。初始化成功后用默认配置重建后端关闭迁移。启动会连接已启用渠道，详见第 3 节。

```sh
docker compose config --quiet
docker compose up -d --wait
docker compose ps
```

打开 `http://127.0.0.1:8081/channels`，按第 5 节验证。停止服务用 `docker compose stop`。

- **升级**：先记录旧版完整提交号和配置，将 `.env` 中的 `VERSION` 设为目标 `sha-完整提交号` 或 `v1.2.3` 等已发布标签。执行 `docker compose pull backend frontend`，再执行 `docker compose up -d --wait`。首次体验可用 `latest`。
- **回滚**：先确认旧版本兼容当前库，恢复对应的 Compose 文件、原密钥和固定镜像版本，设置 `MIGRATE=false`，再按相同的拉取和启动步骤切换。不会回退数据库。
- **已有源码目录**：可直接用 `make deploy`、`make upgrade` 或 `make rollback VERSION=v1.0.0`。命令行覆盖仅当次生效，回滚后同步更新 `.env`，避免下次启动切回新版。

## 1. 手动构建同一版本的两个产物

在干净的构建工作区从仓库根目录执行。使用 JDK 25、Maven、Node.js 和 npm。本轮验证使用 Maven 3.10.0、Node.js 26.13.0 和 npm 11.20.0。记录 Git 提交号和产物校验值，保留上一版。

```sh
set -eu
git rev-parse HEAD
(cd backend && mvn verify)
(cd frontend && npm ci --ignore-scripts --no-audit --no-fund && npm run build)
test -s frontend/dist/index.html
```

在 `backend/` 中检查可执行包。校验命令失败时停止发布。

```sh
set -eu
JAR=target/agentfoundry-backend-0.1.0-SNAPSHOT.jar
entries=$(jar tf "$JAR")
if printf '%s\n' "$entries" | grep -Eq '(^|/)(application-local\.[^/]+|\.env(\.[^/]+)?)$'; then
  echo '发现本地配置，停止发布' >&2
  exit 1
fi
for resource in application.yml db/migration/V1__init.sql mapper/ChannelMapper.xml; do
  printf '%s\n' "$entries" | grep -Fx "BOOT-INF/classes/$resource"
done
```

仅分发 `backend/target/agentfoundry-backend-0.1.0-SNAPSHOT.jar` 和 `frontend/dist/` 下的静态文件。不要复制整个 `target/`、源码或本地配置。开发用的 `application-local.yml` 仍可由 `mvn spring-boot:run` 加载，打包时排除。构建机器上也不要放真实凭据。

## 2. 准备配置和停机窗口

通过服务管理器的受保护配置注入下列变量。不要把值写入命令行、前端构建变量或发布记录。

| 变量 | 要求 |
| --- | --- |
| `AGENTFOUNDRY_DB_URL` | 指向已准备好的专用库，例如 `jdbc:mysql://<数据库主机>:3306/agentfoundry?serverTimezone=UTC&characterEncoding=utf8`。按目标环境配置数据库连接保护。 |
| `AGENTFOUNDRY_DB_USERNAME` | 专用账号。确认具备业务表读写和本次已批准的 Flyway 脚本所需权限。 |
| `AGENTFOUNDRY_DB_PASSWORD` | 由部署环境注入的数据库密码。 |
| `AGENTFOUNDRY_CRYPTO_KEY` | 推荐将 32 字节随机密钥编码为 Base64。独立备份并记录版本。升级、回滚、恢复同一数据库时沿用原密钥，否则历史模型、MCP 和渠道凭据无法解密。 |

1. 核对数据库实例和 [迁移脚本](../backend/src/main/resources/db/migration/)。直接运行 JAR 默认启用 Flyway，脚本及 Compose 默认关闭。当前初始版本为 `V1__init.sql`。首次建表或升级前先取得迁移授权并验证备份可恢复。已有库需核对 `flyway_schema_history`，校验失败时暂停，不要盲目执行 clean、repair 或手改业务表。
2. 确认后端主机能访问模型服务、MCP 和飞书 API 及长连接。MCP 配置中的 `127.0.0.1` 指后端所在网络环境。核对[飞书权限与事件订阅](./design/channel-feishu.md#22-飞书应用必需权限清单)，启用机器人并订阅 `im.message.receive_v1`。
3. 升级时暂停新请求，检查运行记录与各渠道收件箱，等待在途任务结束。记录未处理消息和渠道启用状态。停止旧进程，保留一致的数据库备份、旧 JAR、静态目录和配置版本。不要用两个进程同时连接同一库或同一机器人。

## 3. 启动后端

在仅含发布 JAR 的运行目录执行。以下检查只确认变量非空。启动成功仍需核对凭据解密和渠道连接。

```sh
set -eu
: "${AGENTFOUNDRY_DB_URL:?缺少数据库地址}"
: "${AGENTFOUNDRY_DB_USERNAME:?缺少数据库账号}"
: "${AGENTFOUNDRY_DB_PASSWORD:?缺少数据库密码}"
: "${AGENTFOUNDRY_CRYPTO_KEY:?缺少主密钥}"
exec java -jar agentfoundry-backend-0.1.0-SNAPSHOT.jar --server.address=127.0.0.1 --server.port=8080
```

**启动会更新收件箱并连接已启用的渠道。** 中断的 `QUEUED`、`PROCESSING` 消息会标为 `FAILED`，不会自动重发。渠道连通且绑定可用 Agent 后，会自动补跑 24 小时内的 `PENDING_AGENT`。每个会话最多积压 10 条，超期记录转为 `EXPIRED`。恢复数据库副本做演练时，先隔离真实外部服务，防止重复回复或触发工具。

关闭 Flyway 仍会写收件箱。开发参数 `--agentfoundry.channel.receive-only=true` 会把新消息标为 `IGNORED`，停止回复和补跑，移除参数后也不会补发这些测试消息。正常部署不要开启。

## 4. 托管静态页面和流式接口

将 `dist/` 内的文件放到示例中的静态根目录。下面的 Nginx 配置放在 `http` 块内，按实际目录调整。先运行 `nginx -t`，通过后按环境流程加载。上游网关也需关闭 SSE 缓冲，空闲超时应覆盖最长无输出时段。

```nginx
server {
    listen 127.0.0.1:8081;
    server_name localhost;
    root /srv/agentfoundry/current/dist;

    location /api/ {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 3600s;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

保留 `/api/` 前缀，确保 `POST /api/playground/chat/stream` 到达后端。Vite 的 5173 端口和开发代理不参与发布。

## 5. 开放入口前的检查

在部署机执行。Compose 仅检查 8081，手动部署还可检查 8080。以下命令只显示 HTTP 状态码和内容类型，避免打印运行记录。预期 API 为 200 JSON，页面为 200 HTML。再在管理端确认运行记录实际加载成功。

```sh
set -eu
curl -fsS --max-time 10 -o /dev/null -w '%{http_code} %{content_type}\n' \
  'http://127.0.0.1:8081/api/admin/runs?page=1&pageSize=1'
curl -fsS --max-time 10 -o /dev/null -w '%{http_code} %{content_type}\n' \
  http://127.0.0.1:8081/channels
```

| 检查 | 通过条件与异常处理 |
| --- | --- |
| 访问控制 | 未授权访问无法进入页面或直接调用 API。若可绕过代理，保持入口关闭。 |
| 数据库及配置 | 进程持续运行，迁移完成，管理端能读取配置。使用授权测试模型完成一次对话，解密失败先核对密钥版本。 |
| Playground | 刷新子路由可打开。长回答逐段出现，停止后可从运行记录核对结果。若一次性输出，检查各级代理缓冲与超时。 |
| MCP | 在授权的测试环境同步工具并执行一次只读调用。断连后写入结果可能未知，先核对远端，避免重复操作。 |
| 飞书 | 在专用测试渠道确认 `CONNECTED`。首次握手超过 45 秒进入 `ERROR` 时检查凭据、网络和事件订阅。私聊有回复，群聊不 @ 时静默，只 @ 指定机器人时仅该机器人回复。 |
| 收件箱 | 核对消息详情、关联 Run 和送达结果。Run 完成但收件箱失败时检查卡片和文本降级日志，勿直接重跑工具。仅在无其他待办的测试渠道验证解绑排队和重新绑定补跑。 |

## 6. 回滚

1. 启动失败、出现重复回复或关键链路异常时，关闭入口，停止新进程。记录版本、时间、请求 ID、Run ID 和收件箱状态。避免采集凭据、消息正文和完整请求头。
2. 核对旧版本与当前数据库结构兼容性。兼容时切回旧 JAR 和静态目录，恢复原配置及主密钥。若不兼容，先评估发布后新增数据和外部操作，经授权后按备份恢复方案处理。不要直接覆盖现库。
3. 确认只有旧版一个实例运行，重复第 5 节检查。逐条核对中断任务的外部结果和待办补跑情况，确认无重复操作后再开放入口。

## 7. 本轮发布前回归记录

基于 `8ee5d2e` 加本轮修复，在隔离构建目录验证。以下结果不替代目标环境验收。

| 范围 | 已验证 |
| --- | --- |
| 后端 | `mvn -o test` 和 `mvn -o verify` 均通过，79 项测试无失败、无跳过。覆盖模型中断、超时、取消、工具断连不重发、异常信息隔离、收件箱去重、通知过期、连接替换及卡片降级。 |
| 发布包 | 加入无敏感内容的本地配置标记后，普通包和可执行 JAR 均未包含标记文件。可执行包保留应用配置、迁移和映射。用不可达的本机 MySQL 地址并关闭迁移启动，进程以状态码 1 退出。 |
| 前端 | 离线安装锁定依赖后 `npm run build` 通过。离线模拟覆盖中文分片、异常断流、HTTP 400、无 Run ID、取消未确认及迟到响应。 |
| 现有开发进程 | 只读核对运行列表和开发代理，非法 ID 或收件箱状态返回 400，不存在的 Run 返回 404。此前真实飞书已验证私聊、群聊、补跑和连续上下文。 |

目标环境仍需验证入口鉴权、Nginx 配置与流式转发、授权数据库迁移和备份恢复，以及本轮修复版本的真实飞书收发。
