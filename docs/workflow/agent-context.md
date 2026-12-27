# Agent 协作与知识沉淀规范

本规范面向多会话、多工具（Claude Code、Codex、Antigravity 等）协作场景，目标是在代码持续增长时保持低冷启动成本，并避免文档与实现脱节。

## 四层上下文模型

| 层级 | 文件 | 加载方式 | 维护原则 |
| --- | --- | --- | --- |
| 默认入口 | [AGENTS.md](../../AGENTS.md)、[CLAUDE.md](../../CLAUDE.md) | 每次新会话自动加载 | 保持精简（不超过 120 行）。只放启动流程、按任务路由表和必守红线，不写长篇实现说明 |
| 代码地图 | [code-map.md](../code-map.md) | 按需查阅 | 记录前后端模块入口、关键契约、测试位置与跨端联动清单。不复制目录树、字段列表和 DDL |
| 长期事实 | [architecture.md](../architecture.md)、[business-rules.md](../business-rules.md)、[design/](../design/)、[decisions/](../decisions/README.md)、[deployment.md](../deployment.md) | 按任务路由选读 | 每条业务规则与模块边界只维护一处，其余位置使用相对链接和锚点 |
| 动态交接 | [current.md](../iterations/current.md)、[hardening.md](../iterations/hardening.md) | 会话启动与收尾读写 | 维护当前进行中/待验收任务表与滚动的「近期演进摘要」，为下一次会话提供时间线上下文 |

`AGENTS.md` 是唯一规则入口；`CLAUDE.md` 仅做指针引用，不重复正文。项目级技能统一维护在 `.agents/skills/`（并通过 `.claude/skills/` 软链共享给 Claude Code）。

## 会话启动流程（防止盲目扫描）

1. 先读 [current.md](../iterations/current.md)，确认当前未完任务、待验收缺口以及最近几次重要演进。
2. 按 [AGENTS.md](../../AGENTS.md#按任务查阅) 的任务路由，只打开与本次任务直接相关的专题文档和 [code-map.md](../code-map.md) 对应条目。
3. 涉及具体字段、SQL、接口参数或配置默认值时，直接看源码、测试和 [Flyway 脚本](../../src/main/resources/db/postgresql/)，不凭记忆假设。

## 交接增强模式（持续沉淀闭环）

每次完成一项有实质变化的任务或迭代收尾时，按以下矩阵回写仓库事实（可使用 `session-handoff` 技能逐项核对）：

| 本次改动类型 | 必须同步沉淀的内容 |
| --- | --- |
| 新增/调整模块、包依赖或对外契约 | 更新 [architecture.md](../architecture.md)、[code-map.md](../code-map.md)，必要时补充 [ArchitectureBoundaryTest](../../src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java) |
| 新增/修改业务规则、权限或数据归属 | 更新 [business-rules.md](../business-rules.md) 及对应 [design/](../design/) 专题 |
| 重大技术取舍或不可逆架构决定 | 在 [decisions/](../decisions/README.md) 新增一条 ADR，写明备选方案、理由、代价与复评条件 |
| 前端新增页面、公共封装或流式交互变化 | 更新 [code-map.md](../code-map.md) 与 [CONTRIBUTING.md](../../CONTRIBUTING.md#前端) |
| 发现但不阻断当前交付的问题 | 记入 [hardening.md](../iterations/hardening.md)，写明场景与复现/验证方法 |
| 任意阶段性交付或大重构 | 更新 [current.md](../iterations/current.md) 的任务状态，并在「近期演进摘要」顶部追加一行摘要 |

### 近期演进摘要滚动规则

- 固定保留最近 **5~8 条** 重要演进，每条严格一行：`日期 | 主题（分支或提交） | 确立的新事实与查阅入口`。
- 超过上限或迭代收尾时，先确认旧条目中仍需长期遵守的约定已落入「长期事实」或「代码地图」，再裁掉最旧条目；详细历史通过 `git log` 追溯，不另建历史归档文档。

## 防腐化与防噪音约束

- **禁止写入易过期细节**：文档中不复制完整目录树、POJO/DTO 字段清单、配置项全量表或建表 DDL，统一链接到源码与迁移脚本。
- **自动化守门**：
  - [ArchitectureBoundaryTest](../../src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java) 校验模块依赖红线；
  - [DocumentationIntegrityTest](../../src/test/java/com/agentfoundry/DocumentationIntegrityTest.java) 校验文档相对链接、标题锚点与入口篇幅上限。
- **隔离临时产物**：联调脚本、日志、临时截图留在 `.run/`（已忽略）或临时目录，不纳入 Git，避免污染后续会话的代码搜索。
