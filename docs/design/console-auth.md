# 控制台认证接口契约

[二期身份认证](https://github.com/neobinary997/agent-foundry/issues/254)的前后端联调基线。本文约定目标接口，当前上线能力见 [README](../../README.md#当前状态)。访问范围以[权限矩阵](../business-rules.md#控制台认证与权限)为准，登录状态与 Agent 对话按[服务端 Session 决策](../decisions/0001-login-session.md)分别管理。

## 请求与响应

同源请求携带 Session Cookie，设置 `HttpOnly`、`SameSite=Lax`，HTTPS 下设置 `Secure`。登录成功轮换会话标识。请求体使用 JSON，表中未标可选的请求字段均必填。服务器从登录态取得操作人，路径中的 `{id}` 只指定管理目标。

除探针和成功建立的 SSE 外，返回 [ApiResponse](../../backend/src/main/java/com/agentfoundry/common/api/ApiResponse.java)。成功为 HTTP 200、`code=OK`，无返回值和错误时 `data=null`。`requestId` 与响应头 `X-Request-Id` 一致，错误提示使用 `message`，前端按 HTTP 状态和 `code` 分支。认证响应禁止缓存。

### 登录与本人操作

| 方法与路径 | 输入 | 成功时的 data |
| --- | --- | --- |
| `GET /api/auth/csrf` | 无 | `headerName` 固定为 `X-CSRF-TOKEN`，`token` 为非空字符串 |
| `POST /api/auth/login` | `username`、`password` | `CurrentUser` |
| `GET /api/auth/me` | 无 | `CurrentUser` |
| `POST /api/auth/change-password` | `currentPassword`、`newPassword` | `null`，重新登录 |
| `POST /api/auth/logout` | 无 | `null`，销毁当前 Session |

`CurrentUser` 含正整数 `id`、字符串 `username` 和 `displayName`、枚举 `role`（`ADMIN` 或 `SUPER_ADMIN`）、布尔值 `mustChangePassword`。首次登录或重置后认证成功仍返回 200，示例如下。

```json
{
  "code": "OK",
  "message": "success",
  "data": {
    "id": 1,
    "username": "example",
    "displayName": "示例用户",
    "role": "ADMIN",
    "mustChangePassword": true
  },
  "requestId": "<request-id>"
}
```

1. 页面加载时用 `me` 恢复身份。`mustChangePassword=true` 时只进入改密流程，不恢复业务页面。账号切换、退出或登录失效时清除用户与对话缓存。跨标签页只通知状态变化，各页重新查询本人身份，丢弃旧身份下的待处理写入结果。
2. 登录前获取 CSRF 信息。所有写请求均带返回的请求头，包括登录、退出、`POST /api/playground/chat/stream` 和取消。按 [Spring Security 的 CSRF 生命周期](https://docs.spring.io/spring-security/reference/servlet/exploits/csrf.html)，登录、退出或本人改密成功后丢弃旧值，下次写入前重新获取。令牌仅存于内存。
3. 匿名用户仅可访问 `POST /api/auth/login`、`GET /api/auth/csrf` 和 `GET /api/health/ready`。已登录用户按[权限矩阵](../business-rules.md#控制台认证与权限)访问，强制改密期间也可刷新 CSRF 令牌。探针仅报告就绪或不可用（200 或 503）。SSE 建流前完成全部校验，失败返回 JSON，不重定向。前端先检查状态和内容类型，不自动重放写请求或对话。
4. [过滤链](../../backend/src/main/java/com/agentfoundry/auth/AuthSecurityConfig.java)按方法与路径授权。控制器通过 `@AuthenticationPrincipal CurrentUser` 读取登录身份。写请求只接受 CSRF 请求头，拒绝跨域来源。代理保留外部主机名和端口，TLS 终止配置见[部署说明](../deployment.md#托管静态页面与流式接口)。

### 用户管理与日志查询

| 方法与路径 | 输入 | 成功时的 data |
| --- | --- | --- |
| `GET /api/admin/users` | 可选 `keyword`（账号或显示名包含）、`role`、`enabled`、分页 | `PageResult<User>`，按 ID 倒序 |
| `POST /api/admin/users` | `username`、`displayName`、`role`、`temporaryPassword` | `User`，默认启用 |
| `PUT /api/admin/users/{id}` | `displayName`、`role` | `User`，账号名不可更改 |
| `PATCH /api/admin/users/{id}/enabled` | `enabled` | `User` |
| `POST /api/admin/users/{id}/reset-password` | `temporaryPassword` | `null` |
| `GET /api/admin/login-logs` | 可选 `userId`、`username`、`result`、`from`、`to`、分页 | `PageResult<LoginLog>`，按事件时间、ID 倒序 |

- `User` 在 `CurrentUser` 基础上增加布尔值 `enabled` 和可空时间 `lastLoginAt`。账号名去首尾空白后仅允许 1～64 个 ASCII 字母、数字、点、下划线或连字符，统一转小写再查重、存储和登录。显示名去首尾空白后为 1～64 个字符。
- 密码字段遵循[统一密码规则](../business-rules.md#账号与登录失效)。本人改密须设置不同的新密码。临时密码由管理员提交，提交成功或关闭表单即清空。
- 列表使用查询参数，默认 `page=1`、`pageSize=20`，页码从 1 开始，每页 1～100 条。[PageResult](../../backend/src/main/java/com/agentfoundry/admin/dto/PageResult.java) 包含 `items` 数组、过滤后的 `total`、`page`、`pageSize`。
- 日志筛选条件取交集，账号规范化后精确匹配。时间用 ISO 8601 UTC 字符串，按浏览器本地时间展示。查询范围为 `[from, to)`，可省任一端，同时指定时须 `from < to`。

## 错误与恢复

| HTTP | code | 条件与处理 |
| --- | --- | --- |
| 400 | `BAD_REQUEST` | 格式、枚举、分页、时间范围或密码策略不符，提示字段，不回显输入值 |
| 400 | `CURRENT_PASSWORD_INVALID` | 本人改密时原密码错误，保留当前登录 |
| 401 | `INVALID_CREDENTIALS` | 登录账号不存在、停用或密码错误，统一提示“账号或密码错误” |
| 401 | `UNAUTHENTICATED` | 受保护请求无有效登录，清理状态并回到登录页 |
| 403 | `PASSWORD_CHANGE_REQUIRED` | 已登录但尚未改密，进入改密流程 |
| 403 | `FORBIDDEN` | 角色不允许，保留登录并显示无权限 |
| 403 | `CSRF_INVALID` | 令牌缺失或失效，重新确认身份并获取令牌，等待用户重新操作 |
| 404 | `NOT_FOUND` | 目标不存在，或请求不可见的私有会话或 Run |
| 409 | `ALREADY_AUTHENTICATED` | 已登录时重复登录 |
| 409 | `USERNAME_EXISTS` | 规范化后账号名冲突 |
| 409 | `SELF_DISABLE_FORBIDDEN` / `LAST_SUPER_ADMIN` | 停用本人或违反[管理员保护规则](../business-rules.md#账号与登录失效) |
| 409 | `CONFLICT` | 删除时会话已变更，或存在[运行归属冲突](../business-rules.md#playground-归属) |
| 429 | `LOGIN_RATE_LIMITED` | 从触发限制的请求起返回，`Retry-After` 给出剩余秒数，不返回用户或锁定详情 |
| 500 | `INTERNAL_ERROR` | 返回通用提示，按 `requestId` 排查 |

受保护请求先判断登录是否有效，再区分 CSRF、强制改密和权限错误。登录失败遵循 [OWASP 统一失败响应建议](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#authentication-responses)。未知和停用账号也按相同阈值对外限流，避免通过 429 探测账号。未知账号的计数使用有容量和过期限制的临时存储，不创建用户。

```json
{"code":"UNAUTHENTICATED","message":"请重新登录","data":null,"requestId":"<request-id>"}
```

## 登录事件

`LoginLog` 含正整数 `id`、可空 `userId`、规范化账号快照 `username`、来源地址 `sourceIp`、`eventType`、`result`、可空 `reasonCode` 和发生时间 `createdAt`。未知账号的 `userId` 为 `null`。默认使用连接对端地址，只有对端为明确配置的可信代理时才解析转发头。

| eventType | result | reasonCode |
| --- | --- | --- |
| `LOGIN` | `SUCCESS` | `null`，包括进入强制改密的登录 |
| `LOGIN` | `FAILURE` | `BAD_CREDENTIALS`、`UNKNOWN_USER` 或 `DISABLED` |
| `LOGIN` | `LOCKED` | `LIMIT_REACHED`（首次触发）或 `RATE_LIMITED`（限制期内） |
| `LOGOUT` | `SUCCESS` | `null`，仅主动退出 |

[认证事件发布器](../../backend/src/main/java/com/agentfoundry/auth/LoginEvents.java)在登录会话建立、主动退出或失败判定所在事务结束后发布 [LoginEvent](../../backend/src/main/java/com/agentfoundry/auth/LoginEvent.java)。一次操作只产生一条事件，触发限制时不重复记录失败。日志独立提交，认证回滚不撤销失败事件。日志写入失败时按请求 ID 告警，不改变认证结果。详细原因仅对获授权的日志查询可见。

密码、哈希、初始化凭据、Cookie、会话标识、CSRF 值和原始异常不得进入日志、运行记录或错误响应。仅由专用端点发送 CSRF 信息，Session Cookie 仅通过响应头设置。禁止记录认证请求体、敏感请求头和 SQL 绑定值。用户视图不返回任何密码字段。

## 实现分工

| 任务 | 负责的接口与持久化边界 |
| --- | --- |
| #256 | 就绪探针和健康检查调用方 |
| #257 | 建立 `SysUserMapper` 与 XML，负责账号规范化、按账号和 ID 查询、插入、初始化与 BCrypt 校验 |
| #258 | 登录、本人身份、退出、改密、事件发布和 Session 撤销。扩展同一 Mapper 维护失败次数、锁定、最近登录时间和本人密码。随登录接入基础过滤链和 CSRF 接口 |
| #259 | 完善安全过滤链、角色矩阵、统一身份读取和错误响应，验证 CSRF、Cookie、代理与异步派发，覆盖普通 API 和 SSE |
| #260 | 用户管理接口，复用账号插入和撤销能力，扩展 `SysUserMapper` 的分页、管理员保护、编辑、启停与重置 |
| #261 | 消费登录事件，负责 `SysLoginLogMapper` 与 XML、日志写入和分页接口 |
| #262 | 扩展 `ChatSessionMapper`、`AgentRunMapper`、`ChatMessageMapper` 与 XML，落实[私有会话与运行访问](../business-rules.md#playground-归属) |
| #263～#265 | 依次负责公共登录态与请求封装、用户管理页、登录日志页。#263 可先用本契约模拟响应 |
| #266 | 核对整体验收、新装、升级和回滚，参见[V2 升级与归属](../database-schema.md#v2-升级与归属) |
