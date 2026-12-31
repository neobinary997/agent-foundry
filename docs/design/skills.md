# Agent Skills

## 新建与导入

在[技能管理](../../frontend/src/pages/SkillsPage.tsx)新建或导入一个 ZIP。管理员检查指令与资源后启用，在 Agent 编辑页的「知识库、技能与 MCP」中绑定。多个 Agent 可以共享同一技能。绑定要求模型支持工具调用，推理步数至少为两步。若需自动加载并继续读资源，至少留出第三步用于回答。

技能包采用 [Agent Skills 开放规范](https://agentskills.io/specification)的目录和渐进加载方式。下面的示例可直接粘贴到 SKILL.md，在编辑器中另建 `references/template.md` 并填写模板。

```markdown
---
name: weekly-report
description: 根据用户提供的工作记录整理周报与下周计划。
---

读取 references/template.md，按模板整理记录。
未提供的数据标注为待补充，不能自行补全。
```

ZIP 可以直接包含 SKILL.md，也可以包含与技能同名的单个顶层目录。导出使用后一种形式。导入一律创建停用的技能，同名冲突不会覆盖。保留原始 Markdown 和资源字节，忽略 macOS 打包元数据。UTF-8 文本可以编辑，二进制文件仅保存与导出。文件数、大小、名称和路径限制由[包校验](../../src/main/java/com/agentfoundry/skill/SkillPackage.java)和[归档读写](../../src/main/java/com/agentfoundry/skill/SkillArchive.java)统一执行。条目不会解压到宿主目录。

## 授权与版本

技能是共享配置。上传前移除凭据和非必要的内部资料。平台只拦截部分常见敏感路径，技能包会保存在数据库中，管理员可以查看和导出，指令和读取的文本会发送给模型。外部技能须审核内容和目标 Agent 的工具权限。包内脚本只按静态资源处理，不提供执行环境。保留 `allowed-tools` 等元数据，不会据此注册工具、安装依赖或扩大 [MCP 白名单](mcp-integration.md#工具权限)。

每次保存写入一个不可变版本，包含完整资源快照。启停操作不改动版本。保存时校验编辑开始时的版本和启用状态，单独启停时校验列表中的版本和原状态。冲突时先刷新并核对当前内容。旧版本随技能一起删除，当前界面只编辑、导出最新版本。绑定与删除遵循[配置规则](../business-rules.md#配置与删除保护)。

## 运行流程

1. 出队时获取已绑定且已启用的技能摘要与版本。[装配层](../../src/main/java/com/agentfoundry/assembly/SkillContext.java)只将名称和描述加入模型的技能目录。
2. 模型可调用 `load_skill` 获取指令与可读资源清单。Playground 和飞书支持用 `/weekly-report 本周工作记录…` 显式指定，命中本轮目录时在第一次推理前通过同一个工具加载。指令加载与资源读取均计入工具调用数。自动激活需要模型先做一次选择。
3. `read_skill_resource` 只接受本轮已加载技能清单内的相对路径。长文本通过返回的 nextOffset 续读。每次加载或读取均校验绑定和启用状态，使用本轮固定的内容版本。停用和解绑不能撤回已发送给模型的内容。
4. 技能指令和文件清单超出单工具结果上限时加载失败。可缩短指令、拆分参考资料或调整 Agent 的工具结果上限。本轮指令在上下文压缩时保留，必要指令无法放入上下文时终止运行。资源内容仍受普通工具压缩策略约束。
5. 工具事件与历史只记录加载摘要，含名称、版本和资源路径。下轮不回放技能调用和文件正文。用户输入、模型最终回答和 MCP 工具结果仍按[历史规则](agent-runtime.md#会话与上下文)处理。

## 验证

- [归档测试](../../src/test/java/com/agentfoundry/skill/SkillArchiveTest.java)覆盖 YAML、资源字节往返、路径冲突和解压限额。
- [运行测试](../../src/test/java/com/agentfoundry/assembly/SkillContextTest.java)用模拟模型验证手动与自动加载、分页读取、摘要和跨轮隔离。
- [临时数据库测试](../../src/test/java/com/agentfoundry/knowledge/KnowledgePostgresTest.java)覆盖版本固定、并发修改、停用和解绑。[容器冒烟](../../scripts/check-postgres.mjs)经真实 HTTP 完成创建、导出、删除、重新导入。
