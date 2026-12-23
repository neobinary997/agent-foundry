# 数据关系与升级

表、列、索引和默认值以 [Flyway 脚本](../src/main/resources/db/migration/)为准，查询和写入条件见 [Mapper XML](../src/main/resources/mapper/)。表间引用由应用维护，没有物理外键。排查时间范围时按 UTC 对齐。

## 跨表约束

| 排查场景 | 需要核对的关系 |
| --- | --- |
| 配置能保存但不能执行 | 数据库允许部分引用为空，执行前仍要满足[模型、Agent 和渠道条件](business-rules.md#配置与删除保护)。工具绑定的空值和空数组有[不同授权含义](design/mcp-integration.md#工具权限) |
| 飞书消息未回复 | 从收件箱的 `run_id` 查执行结果。积压消息可能还没有 Run，运行成功也可能[送达失败](design/channel-feishu.md#发送失败与排查) |
| 渠道换绑 | 收件箱按原始会话键排队，执行历史按[实际分派的 Agent](business-rules.md#飞书换绑后的历史会话)隔离。不能用渠道当前绑定反推历史归属 |
| 删除对话后仍有运行记录 | Run 独立保存归属，原会话可能已不存在。列表、详情和取消操作按[归属规则](business-rules.md#playground-归属)校验 |
| 恢复备份后无法解密 | 数据库中的厂商、MCP 和渠道凭据依赖[原主密钥](deployment.md#连接与密钥配置)，单独恢复数据库不足以恢复调用能力 |

## V2 升级与归属

空库从 [V1](../src/main/resources/db/migration/V1__init.sql) 开始，已有 V1 的库追加 [V2](../src/main/resources/db/migration/V2__auth_and_playground_ownership.sql)。V2 不创建账号，首次启动按[首位管理员初始化](deployment.md#首位管理员初始化)配置。

`chat_session` 和 `agent_run` 的 `owner_user_id` 允许为空，以兼容飞书及旧版写入。迁移不回填旧 Playground 记录，不从发送人或会话键推算属主。

[回滚](deployment.md#回滚)时保留新增表、列和迁移历史。旧程序缺少归属校验，回退期间写入的 Playground 数据也会缺少属主，须关闭外部访问。
