# 0004　以包级 SDK 隔离执行内核与平台装配

2026-12-30 · 已采纳，更新 [0003](0003-bounded-context-modular-monolith.md) 的执行与模型边界。

## 背景与取舍

原有执行器同时理解厂商协议、MCP 注册表和知识检索策略。每接入一类能力都要改动循环，单独测试推理也要准备平台配置。将装配全部放到会话调度器会让历史管理继续承担能力选择。当前只有一个交付物，独立 Maven 模块会提前引入构建与版本维护成本。

## 决策

保留单 Maven 工程，按[模块依赖图](../architecture.md#模块边界)划分包。执行内核只接受中立任务、已绑定模型与可调用工具。平台负责解析配置、授权、检索、历史及持久化。`gateway` 改为 `model` 协议适配包，模型配置与凭据绑定归 `llm`。新增内置工具或 Skill 时，由装配层把指令、资料和操作转换成现有消息与工具契约。此次不增加 Skill 管理功能。

## 代价与复评

Java 包无法提供独立制品的编译隔离，依赖方向由[边界测试](../../src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java)守护。修改 SDK 契约时同时验证[独立调用](../../src/test/java/com/agentfoundry/runtime/AgentRuntimeTest.java)与[平台装配](../../src/test/java/com/agentfoundry/assembly/AgentRunnerTest.java)。出现第二个独立宿主、单独发布或版本隔离的实际需求时，再评估提取 Maven 模块。
