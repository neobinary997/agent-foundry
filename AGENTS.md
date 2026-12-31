# AgentFoundry 协作入口

## 会话启动与收尾

1. **进入任务**：先看[当前迭代](docs/iterations/current.md)了解当前任务与近期演进，再按下方路由表选读对应专题和[代码地图](docs/code-map.md)，不盲扫全库。
2. **开发与决策**：先检查工作区和相关代码，明确目标与验收条件。优先跑通主流程，处理常见失败及越权、泄密、数据损坏风险。范围内可逆选择自行决定，影响产品方向、兼容性、数据或实施范围的重大选择先确认；已授权事项不重复询问。
3. **开发阶段约束**：目前处于开发阶段、产品未定型，无需考虑向前兼容或历史数据迁移，清库重建均可。
4. **并行与任务管理**：[当前迭代](docs/iterations/current.md)是任务和进度的唯一来源，按[本地任务管理](docs/workflow/issue-management.md)拆分、选择和交接。日常开发不查询或更新 GitHub Issue、Milestone 或 Project。同批任务能并行就并行，按[开发协作](docs/workflow/development.md)集中验证、提交和评审；非阻断问题记入[待加固清单](docs/iterations/hardening.md)。
5. **收尾沉淀**：实质改动或迭代收尾时，按[协作与知识沉淀规范](docs/workflow/agent-context.md)（可触发 `session-handoff` 技能）同步受影响文档、代码地图与近期演进摘要，并通过架构边界与文档完整性校验。

## 按任务查阅

按需选读对应章节。版本、参数和接口字段直接查构建文件、源码、测试与迁移脚本。

| 任务 | 入口 |
| --- | --- |
| 模块入口、前后端结构与改动联动 | [代码地图](docs/code-map.md) |
| 新会话上手、知识沉淀与交接规则 | [协作与知识沉淀规范](docs/workflow/agent-context.md) |
| 新模块、依赖方向、部署边界、后续规划 | [架构](docs/architecture.md) · [边界测试](src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java) |
| 重大技术选择和取舍 | [决策记录](docs/decisions/README.md) |
| 配置与业务规则 | [删除保护](docs/business-rules.md#配置与删除保护) · [触发与隔离](docs/business-rules.md#消息触发与会话隔离) · [积压补跑](docs/business-rules.md#积压与补跑) · [飞书换绑](docs/business-rules.md#飞书换绑后的历史会话) |
| 控制台登录、角色与用户隔离 | [认证契约](docs/design/console-auth.md) · [权限矩阵](docs/business-rules.md#控制台认证与权限) · [会话归属](docs/business-rules.md#playground-归属) |
| 同会话串行、上下文、Agent Loop、Playground 取消 | [运行时](docs/design/agent-runtime.md) |
| 模型协议、SSE 分片、工具参数拼接 | [模型协议适配](docs/design/agent-runtime.md#模型协议适配) · [协议测试](src/test/java/com/agentfoundry/model/) |
| 知识库、Embedding、向量存储、RAG 检索 | [知识库](docs/design/knowledge-base.md) |
| 技能包、ZIP、资源读取、手动激活 | [Agent Skills](docs/design/skills.md) |
| 远程 MCP、工具权限、截断、同步取消 | [MCP](docs/design/mcp-integration.md) |
| 飞书接入、ACK、卡片送达、连接故障 | [飞书](docs/design/channel-feishu.md) |
| 表结构、迁移、数据归属 | [存储约定](docs/architecture.md#存储约定) · [Flyway 脚本](src/main/resources/db/postgresql/) |
| 后端 API、前端页面与组件封装 | [后端](CONTRIBUTING.md#后端) · [前端](CONTRIBUTING.md#前端) · [前端代码地图](docs/code-map.md#前端结构索引) |
| 提交、评审、镜像发布 | [提交规范](CONTRIBUTING.md#提交与评审) · [发布流程](CONTRIBUTING.md#维护者发布流程) |
| 本地启动、部署或回滚 | [本地运行](README.md#本地运行) · [部署前检查](docs/deployment.md#启动前检查) · [回滚](docs/deployment.md#回滚) |

## 必守边界

- 环境变量、配置键、类名、变量名和存储键按用途命名，不加项目名前缀，例如 `DB_URL`、`auth.idle-timeout`、`HttpProperties`。包名、镜像地址等需要区分项目的标识保留项目名。
- 后端按限界上下文竖切并保持严格无环依赖（见[架构决策 0003](docs/decisions/0003-bounded-context-modular-monolith.md)与[边界测试](src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java)）。各域 `@Mapper` 留在所属上下文根包且包级私有，SQL 严禁跨上下文读写表；跨上下文通过公开目录、依赖倒置 SPI 或事务事件协作。
- `channel` 和 `playground` 通过 `session` 投递 `InboundMessage`、消费 `AgentEvent`，禁止直调装配、模型、MCP 或会话与内核实现。具体 IM 适配器仅依赖 `channel` 契约。
- 按[包级 SDK 决策](docs/decisions/0004-runtime-sdk.md)隔离执行内核。`assembly` 装配任务和工具，`llm` 绑定模型，`model` 只做协议适配。`runtime` 不依赖平台业务包、Spring、数据库或加解密。
- IM 回调异步投递，分派前先落库去重。同会话串行，渠道与会话队列隔离。所有执行器必须限制步数、单工具耗时和总耗时。工具结果截断后再入上下文。飞书卡片节流更新，已创建的卡片在 `finally` 中关流。
- 凭据用 AES-GCM 加密，主密钥由环境注入。查询脱敏，编辑留空保留密文。日志、异常、运行记录和响应不得暴露凭据。禁止提交本地配置和密钥。
- 控制台使用服务端 Session、CSRF 和角色权限。用户管理及登录日志仅超级管理员可访问。Playground 会话和 Run 按登录用户隔离，飞书独立运行。权限以[权限矩阵](docs/business-rules.md#控制台认证与权限)和[认证契约](docs/design/console-auth.md)为准。
- MyBatis SQL 只写在 [Mapper XML](src/main/resources/mapper/) 中，外部值用 `#{...}` 绑定。禁止注解 SQL 和 `${...}` 拼接外部输入。表结构变更只追加 Flyway 迁移，保留已执行脚本。

## 交付与文档维护

- 只改任务相关内容。按[改动范围选择验证](docs/workflow/development.md#开发与验证)，交付时简述结果、验证情况和仍影响使用的问题。
- **实现细节**以源码、测试、配置和 Flyway 脚本为准。文档只维护长期约定、边界和入口指针，避免复制字段、参数、目录树和 DDL。每条规则只维护一处，其他位置链接到具体章节。
- **收尾校验**同步[协作与知识沉淀规范](docs/workflow/agent-context.md#交接增强模式持续沉淀闭环)要求的文档与近期演进摘要，清理已完成任务与已解决加固项，并确认链接、锚点与边界测试通过。
