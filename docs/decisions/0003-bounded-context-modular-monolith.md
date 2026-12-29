# 0003　后端按限界上下文竖切与单域数据归属

2026-12-27 · 已采纳。运行装配与模型边界由 [0004](0004-runtime-sdk.md) 更新，数据归属和无环依赖继续有效。

## 背景

随着模型、MCP、知识库、用户认证、Playground 与飞书渠道陆续落地，原先按技术层次组织的全局 `admin` 与 `persistence` 包逐渐形成强耦合瓶颈：

- 不同业务域的控制器、服务和 DTO 混在同一个管理包中，跨模块改动的边界模糊；
- 公共 Mapper 被多个上下文直接调用，部分 Mapper XML 存在跨业务域表 `JOIN` 与反向引用检查；
- 出现 `persistence` 与 `knowledge` 的双向循环依赖，`runtime` 与 `playground` 直接依赖数据库实体、Mapper 或凭据解密服务。

## 选择与理由

在保持[单实例单体部署](../architecture.md#为什么只运行一个实例)的前提下，将后端重构为按限界上下文竖切的模块化单体，并由[架构边界测试](../../src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java)在构建期强制守护。

| 方案 | 模块内聚与可演进性 | 边界可执行性 | 运维与开发成本 |
| --- | --- | --- | --- |
| 继续横向分层（`admin` / `persistence`） | 随业务增长持续膨胀 | 难防跨表耦合与循环依赖 | 低 |
| **单体按限界上下文竖切 + 包级私有 Mapper + 单域 SQL** | 高，表与业务契约归属清晰 | 编译器可见性 + 静态边界测试双约束 | 适中，无需拆分进程 |
| 拆分为多进程 / 微服务 | 高 | 网络隔离 | 违背单机单实例定位，引入分布式复杂度 |

确立四项长期约束：

1. **业务域竖切与严格 DAG**：后端按业务与支撑职责划分为 `auth`、`operation`、`llm`、`mcp`、`knowledge`、`agent`、`runtime`、`session`、`playground`、`channel`（含 `channel.feishu`）、`gateway`、`common`、`config`、`health`，全局模块依赖严格无环。
2. **包级私有 Mapper 与单域 SQL**：所有 MyBatis `@Mapper` 接口留在所属上下文根包并声明为包级私有，对外不可见；对应 [Mapper XML](../../src/main/resources/mapper/) 只允许读写本上下文拥有的表，禁止跨上下文表 `JOIN` 或跨表存在性查询。
3. **跨上下文通过显式契约协作**：正向只读查询与名称补齐走公开批量目录接口（如 `LlmModelDirectory`、`McpServerDirectory`、`KnowledgeBaseDirectory`、`AgentDirectory`、`ChannelRunLookup`）；反向删除保护、授权和存在性检查走依赖倒置 SPI（如 `ModelUsageGuard`、`McpServerUsageGuard`、`AgentUsageGuard`、`KnowledgeBaseBindingLookup`、`AgentKnowledgeAccess`、`ChannelExistenceLookup`）；跨上下文生命周期联动走 Spring 事务事件（如 `AgentEnabled`；上下文内部另以 `ChannelChanged` 事务事件和 `LoginEvent` 领域事件解耦异步副作用）。
4. **执行内核与调试入口纯净化**：`runtime` 不依赖任何数据库实体、MyBatis 或 `CryptoService`，只接收 `session` 装配的只读规约（`AgentRunSpec`、`ModelEndpoint`）与记录回调（`RunRecorder`）；`playground` 不直接访问数据表，全部经 `session` 契约协作。

## 后果与复评条件

- **维护代价**：跨上下文展示名称、删除保护或可见性过滤需要在应用层做批量目录查询或 SPI 校验，不再允许一条跨表 SQL 直接完成；新增业务域或新增表时，必须明确数据归属并同步更新[架构边界测试](../../src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java)中的依赖矩阵与表归属表。
- **复评条件**：若未来出现高频大表联合筛选，应用层批量拼装引发可观测性能瓶颈，应通过独立的只读查询视图或物化投影（CQRS 读模型）解决，而非破坏写模型表归属；若平台未来需要拆分独立服务，可直接沿现有上下文边界与 SPI 契约演进。

现行模块结构与入口见[模块边界](../architecture.md#模块边界)与[代码地图](../code-map.md)。
