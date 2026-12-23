# 当前迭代 · v0.2.0 身份认证与基础安全

**目标**　管理员使用个人账号登录。超级管理员可管理账号和查看登录日志。两种角色的 Playground 对话按用户隔离，飞书独立运行。员工门户、SSO、MFA、复杂 RBAC 和通用审计不在本轮范围内。

**下一批建议**　已完成 9/12。从本地 `main` 接续，#264 用户管理页、#265 登录日志页可并行开发，随后由 #266 统一验收。

## 任务表

2026-12-23 从 [v0.2.0](https://github.com/neobinary997/agent-foundry/milestone/1) 和[迭代看板](https://github.com/users/neobinary997/projects/1/views/1)迁入 12 项，当时已完成 3 项、待验收 2 项、待做 7 项。[#254](https://github.com/neobinary997/agent-foundry/issues/254) 是汇总目标，不计入子任务。后续进度以本表为准，按[本地任务管理](../workflow/issue-management.md)更新。

| 编号 | 交付与验收要点 | 优先级 | 直接前置 | 状态 | 交接 |
| --- | --- | --- | --- | --- | --- |
| [#255](https://github.com/neobinary997/agent-foundry/issues/255) | 明确认证接口、角色和错误码。V2 新增用户、登录日志和会话及 Run 归属，保留旧数据 | 高 | — | 已完成 | [PR #268](https://github.com/neobinary997/agent-foundry/pull/268) 已合并 `c509a88` |
| [#256](https://github.com/neobinary997/agent-foundry/issues/256) | 本地与 Compose 改用只读就绪探针，应用及数据库可用返回 200，否则返回 503 | 高 | — | 已完成 | [PR #269](https://github.com/neobinary997/agent-foundry/pull/269) 已合并 `59e1d07` |
| [#257](https://github.com/neobinary997/agent-foundry/issues/257) | 规范账号名，使用 BCrypt。空表时初始化首位超级管理员，缺参安全失败，重复启动不覆盖账号 | 高 | #255 | 已完成 | [PR #271](https://github.com/neobinary997/agent-foundry/pull/271) 已合并 `95e91cb` |
| [#258](https://github.com/neobinary997/agent-foundry/issues/258) | 登录、恢复身份、退出、强制改密。会话轮换、超时、失败限流、按用户撤销和认证事件可用 | 高 | #257 | 已完成 | [PR #273](https://github.com/neobinary997/agent-foundry/pull/273) 含修复 `e2340fc`，已合入 `main` |
| [#259](https://github.com/neobinary997/agent-foundry/issues/259) | 统一保护管理 API 与 Playground。按角色和强制改密状态授权，写请求校验 CSRF，非法 SSE 在建流前拒绝 | 高 | #256、#258 | 已完成 | `3ea56cd` 已合入 `main`。资源归属由 #262 完成 |
| [#260](https://github.com/neobinary997/agent-foundry/issues/260) | 超级管理员可分页查询、创建、编辑、启停和重置账号。保护本人及最后一位可用超级管理员，及时撤销旧会话 | 中 | #259 | 已完成 | `7ebb427` 已合入本地 `main` |
| [#261](https://github.com/neobinary997/agent-foundry/issues/261) | 登录、失败、限流和退出各记一次。仅超级管理员可按账号、结果和时间分页查询脱敏日志 | 中 | #259 | 已完成 | `7ebb427` 已合入本地 `main` |
| [#262](https://github.com/neobinary997/agent-foundry/issues/262) | 按真实用户隔离 Playground、运行记录与取消操作。两个角色都不能读写他人对话、查看无归属历史或取消飞书任务 | 高 | #259 | 已完成 | `7ebb427` 已合入本地 `main` |
| [#263](https://github.com/neobinary997/agent-foundry/issues/263) | 替换占位登录。支持个人菜单、改密、站内回跳、身份恢复和退出，普通请求与流式请求统一处理认证和失效 | 高 | #255 | 已完成 | [PR #272](https://github.com/neobinary997/agent-foundry/pull/272) 含修复 `b5ed83a`，已合入 `main` |
| [#264](https://github.com/neobinary997/agent-foundry/issues/264) | 用户管理页支持查询、创建、编辑、启停和重置密码，提示会话失效。普通管理员不可见且不能通过深链接进入 | 中 | #260、#263 | 待做 | — |
| [#265](https://github.com/neobinary997/agent-foundry/issues/265) | 登录日志页只读，支持条件筛选、清空与分页。普通管理员无权查看，换号不残留旧数据 | 中 | #261、#263 | 待做 | — |
| [#266](https://github.com/neobinary997/agent-foundry/issues/266) | 联调新装、升级、账号权限和用户隔离，回归飞书、探针、代理和 SSE，核实部署与回滚说明 | 中 | #262、#264、#265 | 待做 | — |

## 在途工作

本地 `main` 已包含 #260～#262，尚未推送。账号管理和登录日志的页面由 #264、#265 接续。对外开放前完成 #266。

- **#258、#259 后端**　同一会话并发登录、连续失败计数、回滚事件、角色权限、写入及 SSE 拦截已回归。嵌入式服务验证了代理终止 TLS 时的 Cookie 属性。#266 再验真实数据库行锁和完整 HTTPS 代理链。
- **#260～#262 后端**　[控制台集成测试](../../backend/src/test/java/com/agentfoundry/auth/ConsoleAccessTest.java)使用 H2 和实际 Mapper 验证账号保护、会话撤销、失败事务回滚后日志留存，以及两种角色的会话、运行、预览和取消权限。未连接真实 MySQL，#266 再验并发和升级。
- **#263 前端**　双标签页浏览器验证使用模拟响应，覆盖令牌失效提示、手动重试、同步登录和退出。自动化测试覆盖连续换号和迟到响应，真实账号联调留到 #266。

## 联调与收尾

按[认证契约](../design/console-auth.md)、[权限矩阵](../business-rules.md#控制台认证与权限)和[会话归属](../business-rules.md#playground-归属)验收。#260 复用 #258 的会话撤销能力，#261 消费认证事件，#264、#265 复用 #263 的登录态和导航。

- #259、#262 验证不同角色直接调用 API、流式 POST 和取消接口的结果。未授权时不创建 Run、不调模型和工具。双用户使用同一 Agent 时，列表、总数、预览、详情和删除后的历史都应隔离。
- #266 在获授权的隔离开发环境验证[新装与升级](../database-schema.md#v2-升级与归属)、移除初始凭据、重启、锁定恢复、改密和多端失效。保留旧版无归属数据。飞书回归使用隔离环境，不向真实业务渠道发消息。
- 检查本地和 Compose 探针、Vite 与 Nginx、HTTPS Cookie、SSE，集中运行 `make check`、`make build`、前端测试和 `git diff --check`。更新 README、AGENTS.md 及[部署与回滚](../deployment.md#回滚)说明，记录未验证项。回退旧版前关闭入口。
- 功能稳定后复核[待加固清单](hardening.md)，仅处理仍有实际影响的项。
