# 0001　控制台登录使用服务端 Session

2026-12-23 · 已采纳的二期设计 · [身份认证 Epic](https://github.com/neobinary997/agent-foundry/issues/254)

## 背景

[单实例部署](../architecture.md#为什么只运行一个实例)下，管理员通过同源 Web 控制台访问 API 和 Playground。管理人员停用账号、重置密码或调整权限后，需要让原有登录失效。

## 选择与理由

采用 Spring Security 管理进程内 Session，浏览器通过 HttpOnly Cookie 携带会话标识。服务端可按账号撤销登录，现有单机部署无需额外运行会话存储服务。

| 方案 | 立即撤销旧登录 | 部署与维护 |
| --- | --- | --- |
| 进程内 Session | 在当前进程失效 | 重启后需重新登录 |
| 共享存储的 Session | 在共享存储失效 | 需维护共享存储及过期策略 |
| 自包含 JWT | 需要额外的撤销或版本检查 | 需处理签发、刷新与撤销的一致性 |

## 后果与复评条件

Cookie 认证要求普通写请求和流式 POST 都执行 CSRF 校验。登录态与 Agent 对话历史分别管理，管理端退出不会删除业务会话。接受服务重启后重新登录的代价。若引入多实例、外部客户端或跨重启免登录需求，再评估共享会话或其他认证方式。

实施和验收见[登录生命周期](https://github.com/neobinary997/agent-foundry/issues/258)及[接口鉴权](https://github.com/neobinary997/agent-foundry/issues/259)。本记录只说明决策，当前上线能力见 [README](../../README.md#当前状态)。
