# 当前迭代 · v0.2.0 身份认证与基础安全

**目标**　管理员使用个人账号登录。超级管理员可管理账号和查看登录日志。两种角色的 Playground 对话按用户隔离，飞书独立运行。员工门户、SSO、MFA、复杂 RBAC 和通用审计不在本轮范围内。

**本轮进度**　12/12 已完成，已合入本地 `main`，未推送或发布。目标环境开放前按[部署清单](../deployment.md#开放入口前的检查)核验真实服务。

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
| [#264](https://github.com/neobinary997/agent-foundry/issues/264) | 用户管理页支持查询、创建、编辑、启停和重置密码，提示会话失效。普通管理员不可见且不能通过深链接进入 | 中 | #260、#263 | 已完成 | 浏览器验证查询、新建、编辑、启停、重置和普通管理员深链接拦截 |
| [#265](https://github.com/neobinary997/agent-foundry/issues/265) | 登录日志页只读，支持条件筛选、清空与分页。普通管理员无权查看，换号不残留旧数据 | 中 | #261、#263 | 已完成 | 已验证筛选、清空、分页、时间边界和双标签页换号 |
| [#266](https://github.com/neobinary997/agent-foundry/issues/266) | 联调新装、升级、账号权限和用户隔离，回归飞书、探针、代理和 SSE，核实部署与回滚说明 | 中 | #262、#264、#265 | 已完成 | 隔离环境验收通过，范围见[联调结果](#联调结果) |

## 联调结果

- **新装与升级**　隔离 MySQL 8.4 分别跑通空库建表和[从 V1 追加 V2](../database-schema.md#v2-升级与归属)，验证 V1 备份可恢复。缺少初始账号时启动失败。移除初始配置并关闭迁移后重启，改过的密码仍有效，旧登录被拒绝。无归属的旧对话和 Run 保留且不可见。
- **账号与权限**　按[权限矩阵](../business-rules.md#控制台认证与权限)验证强制改密、跨端撤销、并发失败限流和并发降级保护。用测试库将锁定截止时间移至过去，验证到期后可登录。修复改名后恢复身份仍显示旧名的问题，复核[认证日志脱敏](hardening.md)。
- **浏览器**　用本地真实账号验证两页主流程、密码校验失败后修正、退出及换号。普通管理员没有管理入口，直接访问两页回到模型厂商页，接口拒绝访问。
- **会话与代理**　Vite、HTTPS Nginx 均通过本地模拟模型验证分段 SSE 和[双用户隔离](../business-rules.md#playground-归属)。越权请求未调用模型。核对 Cookie 属性、Compose 探针及 MySQL 暂停和恢复时的 503、200 响应。
- **回归范围**　`make check`、`make build`、前端测试和差异检查通过。飞书使用消息映射、卡片、模拟 HTTP 和收件箱测试，未连接真实机器人或外部模型。已核对[回滚流程](../deployment.md#回滚)，未部署或切换线上版本。
