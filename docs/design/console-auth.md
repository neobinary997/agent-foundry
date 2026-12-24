# 控制台认证契约

角色、登录失效和数据归属见[权限矩阵](../business-rules.md#控制台认证与权限)。接口与错误码查[认证控制器](../../src/main/java/com/agentfoundry/auth/AuthController.java)、[授权过滤链](../../src/main/java/com/agentfoundry/auth/AuthSecurityConfig.java)和[前端请求封装](../../frontend/src/api/client.ts)。

## 身份切换与请求恢复

- 浏览器通过[同源 Cookie](../deployment.md#托管静态页面与流式接口)保持登录。登录成功时轮换 Session 标识。所有写请求都校验 CSRF，包括登录、流式对话和取消。令牌仅存内存，登录、退出或本人改密成功后丢弃。
- 切换身份时清除用户和对话缓存，丢弃旧身份的迟到响应。标签页间只通知状态变化，各页重新获取身份。重复登录保留当前身份，强制改密时只进入改密流程。
- SSE 建流前完成授权，失败时返回 JSON。退出后已建流的请求仍可收尾。CSRF 校验失败时重新确认身份、刷新令牌，**不自动重放写请求或对话**。
- 账号不存在、已停用和密码错误使用相同提示和[限流阈值](../business-rules.md#账号与登录失效)。限流后服务端通过 `Retry-After` 返回剩余秒数。

## 用户管理与日志查询

[账号名](../../src/main/java/com/agentfoundry/auth/UsernamePolicy.java)去掉首尾空白并转为小写后查重和登录，创建后固定。仅修改显示名保留登录，恢复身份时刷新名称。临时密码提交成功或关闭表单后清空。

[登录日志](../../src/main/java/com/agentfoundry/admin/controller/LoginLogAdminController.java)按规范化账号精确匹配，时间范围采用 UTC 半开区间 `[from, to)`，按浏览器本地时间显示。来源地址取连接对端，可能是代理地址。

[登录事件](../../src/main/java/com/agentfoundry/auth/LoginEvents.java)中，强制改密前的登录也算成功。达到阈值及锁定期内的每次尝试均记录限流，超时和重启不记为主动退出。失败事件在账号事务结束后发布，即使回滚也保留审计线索。日志独立提交，写入失败按请求 ID 告警，不改变认证结果。禁止记录认证请求体、凭据、会话标识、CSRF 值和 SQL 绑定参数。
