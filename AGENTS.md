# AgentFoundry 协作入口

先检查工作区和相关代码。按任务选读下表对应章节，跨模块时再补读受影响的部分。版本、参数和接口字段直接查构建文件、源码与测试。

## 按任务查阅

| 任务 | 入口 |
| --- | --- |
| 新模块、依赖方向、部署边界、后续规划 | [架构](docs/architecture.md) |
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

- 只改任务相关内容。后端在 `backend/` 运行 `mvn test`，核心逻辑补离线单测。前端在 `frontend/` 运行 `npm run build`，包含类型检查。交付前检查差异并说明未验证项。
- 业务规则、表结构变更同步更新对应文档。新增模块、协议或渠道同步更新架构和专题。每条规则只在所属文档维护，其他位置链接到具体章节。文档改动检查链接和锚点。
