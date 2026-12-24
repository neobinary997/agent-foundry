# 控制台认证契约

访问范围见[权限矩阵](../business-rules.md#控制台认证与权限)，登录状态与对话历史分开的原因见 [Session 决策](../decisions/0001-login-session.md)。路由与字段查[认证控制器](../../src/main/java/com/agentfoundry/auth/AuthController.java)、[授权过滤链](../../src/main/java/com/agentfoundry/auth/AuthSecurityConfig.java)和[前端请求封装](../../frontend/src/api/client.ts)。

## 登录与本人操作

1. 页面加载时调用 `GET /api/auth/me` 恢复身份。登录成功会轮换 Session 标识。返回 200 且 `mustChangePassword=true` 时只进入改密流程。
2. 登录前从 `GET /api/auth/csrf` 获取请求头名和令牌。所有写请求都带该请求头，包括登录、退出、流式对话和取消。令牌只存在内存中，登录、退出或本人改密成功后丢弃，下次写入前重新获取。
3. 切换账号、退出或登录失效时清除用户和对话缓存。标签页之间只通知状态变化，各页重新获取身份。丢弃旧身份下迟到的响应，避免换号后接着发起对话。
4. 浏览器通过同源 Cookie 保持登录。代理需保留外部主机名和端口，HTTPS 入口按[部署说明](../deployment.md#托管静态页面与流式接口)配置。

## 错误与恢复

SSE 建流前完成授权，授权失败时返回 [JSON](../../src/main/java/com/agentfoundry/common/api/ApiResponse.java)。退出登录后，已建流的请求仍可正常收尾，新业务请求须重新认证。前端先检查状态和内容类型，再按错误码处理，**不自动重放写请求或对话**。排障时使用 `X-Request-Id`。

| 情况 | 处理约定 |
| --- | --- |
| `INVALID_CREDENTIALS` | 账号不存在、已停用或密码错误时统一提示“账号或密码错误” |
| `LOGIN_RATE_LIMITED` | 上述三种情况使用相同[限流阈值](../business-rules.md#账号与登录失效)，触发后返回 429 和 `Retry-After` 剩余秒数 |
| `ALREADY_AUTHENTICATED` | 同一 Session 已登录时再次登录返回 409，保留现有身份。换号须先退出 |
| `UNAUTHENTICATED` | 清除登录态并回到登录页 |
| `CSRF_INVALID` | 重新确认身份并刷新令牌，等待用户重新操作 |
| `PASSWORD_CHANGE_REQUIRED` 或 `CURRENT_PASSWORD_INVALID` | 前者进入改密流程，后者保留当前登录并提示原密码错误 |
| `FORBIDDEN` | 保留登录，提示无权限 |

## 用户管理与日志查询

- [账号名](../../src/main/java/com/agentfoundry/auth/UsernamePolicy.java)去掉首尾空白后，限 1～64 个 ASCII 字母、数字、点、下划线或连字符。查重和登录前统一转成小写。
- [用户管理](../../src/main/java/com/agentfoundry/admin/controller/UserAdminController.java)允许修改显示名和角色，账号名固定。仅修改显示名时保留登录，重新获取本人身份时返回新名称。临时密码提交成功或关闭表单后清空。改密和会话撤销见[账号与登录失效](../business-rules.md#账号与登录失效)。
- [登录日志](../../src/main/java/com/agentfoundry/admin/controller/LoginLogAdminController.java)筛选条件取交集，规范化后的账号精确匹配。用 UTC 查询，按浏览器本地时间显示。范围为 `[from, to)`，相邻区间不会重复统计边界事件。

## 登录事件

[登录事件](../../src/main/java/com/agentfoundry/auth/LoginEvents.java)区分登录成功、失败、限流和主动退出。强制改密前的登录也算成功。达到阈值的请求和锁定期内的每次登录尝试各记一条限流事件，超时和服务重启不记为主动退出。未知账号保留账号快照，用户 ID 为空。来源地址取连接对端，经过代理时可能是代理地址。

失败判定在账号事务结束后发布，即使回滚也保留审计线索。日志独立提交，写入失败按请求 ID 告警，不改变认证结果。详细原因仅供超级管理员查询。禁止记录认证请求体、敏感请求头、密码哈希、会话标识、CSRF 值或 SQL 绑定参数。
