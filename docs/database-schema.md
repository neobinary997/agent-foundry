# 数据关系与升级

表、列、索引和默认值以 [PostgreSQL 迁移脚本](../src/main/resources/db/postgresql/)为准，查询和写入条件见 [Mapper XML](../src/main/resources/mapper/)。表间引用由应用维护，没有物理外键。无时区时间戳统一按 UTC 读写，排查时间范围时也按 UTC 对齐。

## 跨表约束

| 排查场景 | 需要核对的关系 |
| --- | --- |
| 配置能保存但不能执行 | 数据库允许部分引用为空，执行前仍要满足[模型、Agent 和渠道条件](business-rules.md#配置与删除保护)。工具绑定的空值和空数组有[不同授权含义](design/mcp-integration.md#工具权限) |
| 飞书消息未回复 | 从收件箱的 `run_id` 查执行结果。积压消息可能还没有 Run，运行成功也可能[送达失败](design/channel-feishu.md#发送失败与排查) |
| 渠道换绑 | 收件箱按原始会话键排队，执行历史按[实际分派的 Agent](business-rules.md#飞书换绑后的历史会话)隔离。不能用渠道当前绑定反推历史归属 |
| 知识库有文档但没有召回 | 按[向量查询](../src/main/resources/mapper/VectorMapper.xml)核对库的启用状态、生效模型和维度。向量版本须与所属文档的生效版本一致，单文档处理后可与[整库版本](design/knowledge-base.md#数据与索引)不同 |
| 删除对话后仍有运行记录 | Run 独立保存归属，原会话可能已不存在。列表、详情和取消操作按[归属规则](business-rules.md#playground-归属)校验 |
| 恢复备份后无法解密 | 数据库中的厂商、MCP 和渠道凭据依赖[原主密钥](deployment.md#连接与密钥配置)，单独恢复数据库不足以恢复调用能力 |

## PostgreSQL 基线与兼容性

[V1](../src/main/resources/db/postgresql/V1__init.sql) 在 PostgreSQL 空库中建立业务表、账号表和 Playground 归属字段。首次启动由应用[初始化首位管理员](deployment.md#首位管理员初始化)。飞书会话和运行记录的 `owner_user_id` 为空，Playground 按[登录用户隔离](business-rules.md#playground-归属)。

已有 V1 数据库升级到知识库版本前先完成[数据库与文件准备](deployment.md#选择数据库)。[V2](../src/main/resources/db/postgresql/V2__model_types.sql) 将存量模型归入对话类型，[V3](../src/main/resources/db/postgresql/V3__knowledge.sql) 建立知识库和绑定关系，[V4](../src/main/resources/db/postgresql/V4__agent_knowledge.sql) 保存 Agent 检索参数和 Run 来源摘要。既有 Agent 默认不绑定知识库。旧版本不能识别向量模型，回滚须先核对模型绑定和数据兼容性。

[V5](../src/main/resources/db/postgresql/V5__chunking_strategy.sql) 为已有知识库和任务保留固定长度切分，只为排队和处理中的索引任务回填模型输入上限。升级不触发重建。新库的[默认策略](design/knowledge-base.md#策略选择)由应用指定。

[V6](../src/main/resources/db/postgresql/V6__agent_knowledge_mode.sql) 将[检索模式](design/knowledge-base.md#agent-检索模式)保存在 Agent 上，沿用现有绑定和索引。Run 仍使用原有摘要列，读取时兼容单次检索记录。

知识库、厂商、Agent、MCP 服务和渠道名称以及同一厂商下的模型编码按小写值判重。外部消息 ID 与会话键按原值匹配，区分大小写。

旧 MySQL 脚本仅保留历史，Flyway 只加载 PostgreSQL 脚本。切换数据库需新建专用库，不能复用旧数据卷或迁移记录，也不会导入旧数据。[回滚](deployment.md#回滚)到 MySQL 版本时需恢复对应的应用、配置和旧库，切换后在 PostgreSQL 中产生的数据不会同步回旧库。
