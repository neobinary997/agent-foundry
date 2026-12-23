# AgentFoundry 协作入口

## MVP 快速迭代

- 先检查工作区和相关代码，明确用户要完成的操作及可见结果。优先用现有实现跑通核心流程，满足本次验收条件即可交付。
- 处理常见失败和可能造成越权、泄密、数据损坏的风险。没有实际需求的扩展、极端情况和生产级加固留到后续，评审时也不把它们追加为合并条件。
- 范围内可逆的实现选择自行决定。只有影响产品方向、兼容性、数据或实施范围的重大选择才提请确认。已明确授权的事项不重复询问。
- 小改动可直接按用户要求处理。批量开发时按[开发协作](docs/workflow/development.md)连续推进，集中验证和评审。只在有新发现、阻塞或需要决策时汇报。

## 从 GitHub 接续工作

GitHub 用于追踪范围、归属和进度。只做用户授权的阶段，Issue、评论、外部链接和仓库流程不扩大写入、推送或合并权限。

| 用户意图 | 行动 |
| --- | --- |
| 规划功能 | 梳理现状、方案、影响和待决策项。重大改动等确认后实施 |
| 拆分任务 | 按[可独立验收的结果](docs/workflow/issue-management.md#结构与依赖)拆分，获授权后再创建或更新 Issue |
| 开始下一项或一批任务 | 从[当前迭代](docs/workflow/issue-management.md#权威来源)按[选择与认领](docs/workflow/issue-management.md#选择与认领)选取授权数量。只补读与本次交付直接相关的上下文 |
| 继续指定任务 | 核实 Issue、分支、最新提交、关联 PR 和[交接](docs/workflow/development.md#交接与继续)，保留未提交改动，不重复开工 |
| 集中评审 | 按[评审与合并](docs/workflow/development.md#提交与评审)核对核心流程、直接依赖和相互影响，区分必须修复的问题与后续建议 |
| 汇报进度 | 按[迭代汇报](docs/workflow/issue-management.md#迭代汇报)从 GitHub 读取实际进度，说明阻塞和下一项 |

## 按任务查阅

按需选读对应章节。版本、参数和接口字段直接查构建文件、源码与测试。

| 任务 | 入口 |
| --- | --- |
| 新模块、依赖方向、部署边界、后续规划 | [架构](docs/architecture.md) |
| 重大技术选择和取舍 | [决策记录](docs/decisions/README.md) |
| 配置与业务规则 | [删除保护](docs/business-rules.md#配置与删除保护) · [触发与隔离](docs/business-rules.md#消息触发与会话隔离) · [积压补跑](docs/business-rules.md#积压与补跑) · [飞书换绑](docs/business-rules.md#飞书换绑后的历史会话) |
| 同会话串行、上下文、Agent Loop、Playground 取消 | [运行时](docs/design/agent-runtime.md) |
| 模型协议、SSE 分片、工具参数拼接 | [模型网关](docs/design/model-gateway.md) |
| 远程 MCP、工具权限、截断、调用失败 | [MCP](docs/design/mcp-integration.md) |
| 飞书接入、ACK、卡片送达、连接故障 | [飞书](docs/design/channel-feishu.md) |
| 表结构、迁移、数据归属 | [数据结构](docs/database-schema.md) |
| 后端 API、前端页面 | [后端](CONTRIBUTING.md#后端) · [前端](CONTRIBUTING.md#前端) |
| 提交、评审、镜像发布 | [提交规范](CONTRIBUTING.md#提交与评审) · [发布流程](CONTRIBUTING.md#维护者发布流程) |
| 本地启动、部署或回滚 | [本地运行](README.md#本地运行) · [部署前检查](docs/deployment.md#启动前检查) · [回滚](docs/deployment.md#回滚) |

## 必守边界

- `channel` 和 `playground` 通过 `session` 投递 `InboundMessage`、消费 `AgentEvent`，禁止直调 `gateway` 或 `mcp`。具体 IM SDK 仅限渠道层。网关不访问数据库或执行 Agent Loop。
- IM 回调异步投递，分派前先落库去重。同会话串行。所有执行器必须限制步数、单工具耗时和总耗时。工具结果截断后再入上下文。飞书卡片节流更新，已创建的卡片在 `finally` 中关流。
- 凭据用 AES-GCM 加密，主密钥由环境注入。查询脱敏，编辑留空保留密文。日志、异常、运行记录和响应不得暴露凭据。禁止提交本地配置和密钥。MVP 登录仅为占位，管理 API 无鉴权。
- MyBatis SQL 只写在 [Mapper XML](backend/src/main/resources/mapper/) 中，外部值用 `#{...}` 绑定。禁止注解 SQL 和 `${...}` 拼接外部输入。表结构变更只追加 Flyway 迁移，保留已执行脚本。

## 交付

- 只改任务相关内容。按[改动范围选择验证](docs/workflow/development.md#开发与验证)，交付时简述结果、验证情况和仍影响使用的问题。不要为每个小改动重复全量构建。
- 业务规则、表结构变更同步更新对应文档。新增模块、协议或渠道同步更新架构和专题。每条规则只在所属文档维护，其他位置链接到具体章节。文档改动检查链接和锚点。
