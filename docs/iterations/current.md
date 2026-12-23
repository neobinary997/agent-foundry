# 当前迭代 · v0.2.0 身份认证与基础安全

**目标**　管理员使用个人账号登录。超级管理员可管理账号和查看登录日志。两种角色的 Playground 对话按用户隔离，飞书独立运行。员工门户、SSO、MFA、复杂 RBAC 和通用审计不在本轮范围内。

**下一批建议**　先评审 #258，同时修正 #263。确认 #258 的实现可用后，在包含它的工作分支继续 #259。#259 通过后可并行推进 #262、#260、#261。#264 和 #265 各自的前置满足后可并行，最后由 #266 统一验收。

## 任务表

2026-12-23 从 [v0.2.0](https://github.com/neobinary997/agent-foundry/milestone/1) 和[迭代看板](https://github.com/users/neobinary997/projects/1/views/1)迁入 12 项，当时已完成 3 项、待验收 2 项、待做 7 项。[#254](https://github.com/neobinary997/agent-foundry/issues/254) 是汇总目标，不计入子任务。后续进度以本表为准，按[本地任务管理](../workflow/issue-management.md)更新。

| 编号 | 交付与验收要点 | 优先级 | 直接前置 | 状态 | 交接 |
| --- | --- | --- | --- | --- | --- |
| [#255](https://github.com/neobinary997/agent-foundry/issues/255) | 明确认证接口、角色和错误码。V2 新增用户、登录日志和会话及 Run 归属，保留旧数据 | 高 | — | 已完成 | [PR #268](https://github.com/neobinary997/agent-foundry/pull/268) 已合并 `c509a88` |
| [#256](https://github.com/neobinary997/agent-foundry/issues/256) | 本地与 Compose 改用只读就绪探针，应用及数据库可用返回 200，否则返回 503 | 高 | — | 已完成 | [PR #269](https://github.com/neobinary997/agent-foundry/pull/269) 已合并 `59e1d07` |
| [#257](https://github.com/neobinary997/agent-foundry/issues/257) | 规范账号名，使用 BCrypt。空表时初始化首位超级管理员，缺参安全失败，重复启动不覆盖账号 | 高 | #255 | 已完成 | [PR #271](https://github.com/neobinary997/agent-foundry/pull/271) 已合并 `95e91cb` |
| [#258](https://github.com/neobinary997/agent-foundry/issues/258) | 登录、恢复身份、退出、强制改密。会话轮换、超时、失败限流、按用户撤销和认证事件可用 | 高 | #257 | 待验收 | [PR #273](https://github.com/neobinary997/agent-foundry/pull/273) 待评审 |
| [#259](https://github.com/neobinary997/agent-foundry/issues/259) | 统一保护管理 API 与 Playground。按角色和强制改密状态授权，写请求校验 CSRF，非法 SSE 在建流前拒绝 | 高 | #256、#258 | 待做 | — |
| [#260](https://github.com/neobinary997/agent-foundry/issues/260) | 超级管理员可分页查询、创建、编辑、启停和重置账号。保护本人及最后一位可用超级管理员，及时撤销旧会话 | 中 | #259 | 待做 | — |
| [#261](https://github.com/neobinary997/agent-foundry/issues/261) | 登录、失败、限流和退出各记一次。仅超级管理员可按账号、结果和时间分页查询脱敏日志 | 中 | #259 | 待做 | — |
| [#262](https://github.com/neobinary997/agent-foundry/issues/262) | 按真实用户隔离 Playground、运行记录与取消操作。两个角色都不能读写他人对话、查看无归属历史或取消飞书任务 | 高 | #259 | 待做 | — |
| [#263](https://github.com/neobinary997/agent-foundry/issues/263) | 替换占位登录。支持个人菜单、改密、站内回跳、身份恢复和退出，普通请求与流式请求统一处理认证和失效 | 高 | #255 | 待验收 | [PR #272](https://github.com/neobinary997/agent-foundry/pull/272) 已评审，待修正，暂不合并 |
| [#264](https://github.com/neobinary997/agent-foundry/issues/264) | 用户管理页支持查询、创建、编辑、启停和重置密码，提示会话失效。普通管理员不可见且不能通过深链接进入 | 中 | #260、#263 | 待做 | — |
| [#265](https://github.com/neobinary997/agent-foundry/issues/265) | 登录日志页只读，支持条件筛选、清空与分页。普通管理员无权查看，换号不残留旧数据 | 中 | #261、#263 | 待做 | — |
| [#266](https://github.com/neobinary997/agent-foundry/issues/266) | 联调新装、升级、账号权限和用户隔离，回归飞书、探针、代理和 SSE，核实部署与回滚说明 | 中 | #262、#264、#265 | 待做 | — |

## 在途工作

迁入时 `main` 为 `95e91cb`。#255～#258 和 #263 原负责人为 `neobinary997`，其余任务尚未分配。两条在途分支 CI 均通过，尚未合并。继续时先看本地分支差异，不要从头开发。

- **#258 后端**　`feat/258-auth-session` · `11dbaa1` · `.run/worktrees/issue-258`。116 项测试通过。已提供基础过滤链和 CSRF 接口，#259 在此基础上完善权限矩阵、HTTPS Cookie、跨域和异步派发。数据库并发使用模拟行锁，真实验证留到 #266。旧版占位登录无法访问这版后端，不能单独上线。
- **#263 前端**　`feat/263-console-auth` · `eb4f6c4` · `.run/worktrees/issue-263`。21 项测试和构建通过，浏览器使用模拟响应。PR #272 按要求保持开放。换号及令牌恢复问题修正前不验收，前后端需配套交付。
  - 多标签页退出或换号时，各页应立即清除旧身份、对话和 CSRF，重新确认身份。不能让旧页借用新账号提交操作。
  - 登录收到 `CSRF_INVALID` 后，匿名 `me` 的 401 会覆盖原错误。应重新获取令牌，提示用户重试，不自动重放登录或对话。

## 联调与收尾

按[认证契约](../design/console-auth.md)、[权限矩阵](../business-rules.md#控制台认证与权限)和[会话归属](../business-rules.md#playground-归属)验收。#260 复用 #258 的会话撤销能力，#261 消费认证事件，#264、#265 复用 #263 的登录态和导航。

- #259、#262 验证不同角色直接调用 API、流式 POST 和取消接口的结果。未授权时不创建 Run、不调模型和工具。双用户使用同一 Agent 时，列表、总数、预览、详情和删除后的历史都应隔离。
- #266 在获授权的隔离开发环境验证[新装与升级](../database-schema.md#v2-升级与归属)、移除初始凭据、重启、锁定恢复、改密和多端失效。保留旧版无归属数据。飞书回归使用隔离环境，不向真实业务渠道发消息。
- 检查本地和 Compose 探针、Vite 与 Nginx、HTTPS Cookie、SSE，集中运行 `make check`、`make build`、前端测试和 `git diff --check`。更新 README、AGENTS.md 及[部署与回滚](../deployment.md#回滚)说明，记录未验证项。回退旧版前关闭入口。
- 功能稳定后复核[待加固清单](hardening.md)，仅处理仍有实际影响的项。
