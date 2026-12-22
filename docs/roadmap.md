# AgentFoundry 实施路线图与阶段验收

[架构设计](architecture.md) · [协作约定](../AGENTS.md) · [任务列表](https://github.com/neobinary997/agent-foundry/issues) · [判定规则](#decision) · [验收记录模板](#record)

**P2 交付首个可实际使用的版本。** 超级管理员在 Web 后台配置飞书实例、员工映射、测试 Agent 和真实模型，获授权的测试用户在飞书单聊中连续对话，获准人员能从后台复查执行和审计。P4 验证正式发布机制，P5-A 补齐生产级加固，P5-B 对同一交付版本做综合复验。

架构是产品设计与验收的唯一事实来源。本页安排交付顺序，阶段手册把架构条款转成可重复的操作和判据，Issue 界定单项交付。手册中的测试数据、操作顺序和示例参数只用于验证。若发现架构内部矛盾或需要改变设计，按协作约定先提请确认。

## 五阶段索引

| 阶段手册 | 起点 | 完成时必须能证明 |
|---|---|---|
| <a id="p1"></a>[P1 核心领域与运行基础](acceptance/p1.md) | 空库、合成数据、模拟引擎和双 SDK | 双 SDK 各自完成真实模型两轮对话，内存与 SQLite 均能隔离调试、追问、查历史并安全处理关键失败 |
| <a id="p2"></a>[P2 管理后台与飞书真实对话](acceptance/p2.md) | P1 公共接口、授权与持久化 | 从统一工作台按权限进入管理和查询页面，多机器人独立运行，真实飞书对话能追溯至实例、员工、修订、执行与独立审计 |
| <a id="p3"></a>[P3 引擎、工具与离线评测](acceptance/p3.md) | P2 可追溯执行链路 | 双 SDK 权限一致，独立评测能判定试运行资格 |
| <a id="p4"></a>[P4 受控试运行与发布治理](acceptance/p4.md) | P3 冻结候选、方案与离线报告 | 只有证据充分才能发布，风险出现时可停止、暂停、回滚或转人工 |
| <a id="p5"></a>[P5 生产级加固与综合验收](acceptance/p5.md) | P1 至 P4 完整流程及验证记录 | [加固清单](acceptance/p5.md#p5-a)全部交付，四后端和故障场景通过，[架构验收原表逐行有证据](acceptance/p5.md#coverage) |

### 按验收项定位

- **P1**　[1 启动与创建](acceptance/p1.md#p1-1) · [2 两轮调试](acceptance/p1.md#p1-2) · [3 修订、权限与基本禁留](acceptance/p1.md#p1-3) · [4 终态与恢复](acceptance/p1.md#p1-4)
- **P2**　[0 后台框架与工作台](acceptance/p2.md#p2-0) · [1 模型配置](acceptance/p2.md#p2-1) · [2 草稿与绑定](acceptance/p2.md#p2-2) · [3 飞书实测](acceptance/p2.md#p2-3) · [4 身份与撤权](acceptance/p2.md#p2-4) · [5 执行记录](acceptance/p2.md#p2-5) · [6 审计](acceptance/p2.md#p2-6) · [7 渠道管理](acceptance/p2.md#p2-7)
- **P3**　[1 双 SDK](acceptance/p3.md#p3-1) · [2 对话转用例](acceptance/p3.md#p3-2) · [3 冻结与独立性](acceptance/p3.md#p3-3) · [4 离线准入](acceptance/p3.md#p3-4)
- **P4**　[1 分配](acceptance/p4.md#p4-1) · [2 停止](acceptance/p4.md#p4-2) · [3 收益](acceptance/p4.md#p4-3) · [4 发布](acceptance/p4.md#p4-4) · [5 监测与回滚](acceptance/p4.md#p4-5)
- **P5**　[A 加固任务清单](acceptance/p5.md#p5-a) · [B 综合验收](acceptance/p5.md#p5-b) · [1 四后端](acceptance/p5.md#p5-1) · [2 并发与恢复](acceptance/p5.md#p5-2) · [3 安全与留存](acceptance/p5.md#p5-3) · [4 综合复验](acceptance/p5.md#p5-4)

## 从 Issue 到阶段验收

各阶段沿用[固定开发账号](architecture.md#mock-identity)。同一员工跨端共用身份，后续阶段的材料区域、评测和发布范围仅表示业务边界。

<a id="admin-plan"></a>

**P2 后台交付顺序。** [管理后台基础框架](architecture.md#admin-console)先于渠道实例页交付。下一步按 [#251](https://github.com/neobinary997/agent-foundry/issues/251) → [#252](https://github.com/neobinary997/agent-foundry/issues/252) → [#248](https://github.com/neobinary997/agent-foundry/issues/248) 推进。复用已有登录和员工映射，先把已能操作的页面放进统一导航。业务页面按各自前置并行，工作台数据在来源可用后接入。

| 工作 | 直接前置 | 交付与验收 |
|---|---|---|
| W9 [#251](https://github.com/neobinary997/agent-foundry/issues/251) 后台框架 | [#207](https://github.com/neobinary997/agent-foundry/issues/207)、[#239](https://github.com/neobinary997/agent-foundry/issues/239) | 独立登录、工作台入口、响应式侧栏、顶部栏、个人菜单、权限导航与会话切换。按 [P2-0a、0b](acceptance/p2.md#p2-0) 验证 |
| W10 [#252](https://github.com/neobinary997/agent-foundry/issues/252) 员工映射迁移 | [#251](https://github.com/neobinary997/agent-foundry/issues/251)、[#249](https://github.com/neobinary997/agent-foundry/issues/249) | 以已有员工映射验证列表、表单、确认和请求状态，保留旧地址。先用已保存实例联调，[P2-0c](acceptance/p2.md#p2-0) 的实例跳转由 #248 补齐 |
| W11 [#253](https://github.com/neobinary997/agent-foundry/issues/253) 工作台数据 | [#248](https://github.com/neobinary997/agent-foundry/issues/248)、[#222](https://github.com/neobinary997/agent-foundry/issues/222) | 管理员查看实际连接概况和异常实例，员工查看获准的近期执行。核对 [P2-0d](acceptance/p2.md#p2-0)，交给 [#236](https://github.com/neobinary997/agent-foundry/issues/236) 离线联通、[#237](https://github.com/neobinary997/agent-foundry/issues/237) 独立验收 |

W9 交付后，[模型管理 #214](https://github.com/neobinary997/agent-foundry/issues/214)、[Agent 管理 #216](https://github.com/neobinary997/agent-foundry/issues/216)、[会话与执行记录 #222](https://github.com/neobinary997/agent-foundry/issues/222)、[审计日志 #223](https://github.com/neobinary997/agent-foundry/issues/223) 可在各自其他前置满足后接入同一布局。W10 完成后再做渠道实例 #248，无需等待 W11。飞书收发 #227 可独立推进。

**P2 渠道管理交付顺序。** 沿用 #207、#208 和 #238～#242 的登录、来源认证与[统一身份映射](architecture.md#external-identity)，复用 #209、#213、#217～#219 的调试、目标绑定、发送、会话定位和去重。仅实现飞书企业自建应用，企业微信和钉钉留作后续适配。

| 工作 | 直接前置 | 交付内容 |
|---|---|---|
| C1 [#243](https://github.com/neobinary997/agent-foundry/issues/243) | [#242](https://github.com/neobinary997/agent-foundry/issues/242) | 定义适配器契约、实例标识与现有绑定的衔接方式 |
| C2 [#244](https://github.com/neobinary997/agent-foundry/issues/244) | [#243](https://github.com/neobinary997/agent-foundry/issues/243)、[#213](https://github.com/neobinary997/agent-foundry/issues/213) | 管理实例、加密凭据与存储升级 |
| C3 [#245](https://github.com/neobinary997/agent-foundry/issues/245) | [#243](https://github.com/neobinary997/agent-foundry/issues/243)、[#242](https://github.com/neobinary997/agent-foundry/issues/242) | 持久化外部身份映射，让变更从下次请求生效 |
| C4 [#246](https://github.com/neobinary997/agent-foundry/issues/246) | [#244](https://github.com/neobinary997/agent-foundry/issues/244) | 管理连接启停、局部重连与重启恢复 |
| C5 [#247](https://github.com/neobinary997/agent-foundry/issues/247) | [#243](https://github.com/neobinary997/agent-foundry/issues/243)、[#208](https://github.com/neobinary997/agent-foundry/issues/208) | 用飞书官方 SDK 接入 WebSocket 长连接 |
| C7 [#249](https://github.com/neobinary997/agent-foundry/issues/249) | [#244](https://github.com/neobinary997/agent-foundry/issues/244)、[#245](https://github.com/neobinary997/agent-foundry/issues/245)、[#207](https://github.com/neobinary997/agent-foundry/issues/207) | 在 Web 维护实例下的员工映射，既有能力由 [#252](https://github.com/neobinary997/agent-foundry/issues/252) 迁入统一后台 |
| C6 [#248](https://github.com/neobinary997/agent-foundry/issues/248) | [#246](https://github.com/neobinary997/agent-foundry/issues/246)、[#247](https://github.com/neobinary997/agent-foundry/issues/247)、[#207](https://github.com/neobinary997/agent-foundry/issues/207)、[#252](https://github.com/neobinary997/agent-foundry/issues/252) | 在统一后台管理渠道实例，按选中实例进入员工映射 |
| F5 [#227](https://github.com/neobinary997/agent-foundry/issues/227) | [#207](https://github.com/neobinary997/agent-foundry/issues/207)、[#217](https://github.com/neobinary997/agent-foundry/issues/217)、[#218](https://github.com/neobinary997/agent-foundry/issues/218)、[#219](https://github.com/neobinary997/agent-foundry/issues/219)、[#245](https://github.com/neobinary997/agent-foundry/issues/245)、[#246](https://github.com/neobinary997/agent-foundry/issues/246)、[#247](https://github.com/neobinary997/agent-foundry/issues/247) | 接通已启用实例的收发与安全交付 |
| W8 [#231](https://github.com/neobinary997/agent-foundry/issues/231) | [#225](https://github.com/neobinary997/agent-foundry/issues/225)、[#226](https://github.com/neobinary997/agent-foundry/issues/226)、[#213](https://github.com/neobinary997/agent-foundry/issues/213)、[#208](https://github.com/neobinary997/agent-foundry/issues/208)、[#248](https://github.com/neobinary997/agent-foundry/issues/248)、[#249](https://github.com/neobinary997/agent-foundry/issues/249) | 绑定指定草稿，复查映射和授权 |
| C8 [#250](https://github.com/neobinary997/agent-foundry/issues/250) | [#227](https://github.com/neobinary997/agent-foundry/issues/227)、[#231](https://github.com/neobinary997/agent-foundry/issues/231) | 核对两个机器人独立收发与局部故障隔离 |

[#243](https://github.com/neobinary997/agent-foundry/issues/243) 完成后，[#244](https://github.com/neobinary997/agent-foundry/issues/244)、[#245](https://github.com/neobinary997/agent-foundry/issues/245) 和 [#247](https://github.com/neobinary997/agent-foundry/issues/247) 可在各自前置交付后并行。[#232](https://github.com/neobinary997/agent-foundry/issues/232) 验证变更映射与撤权，[#234](https://github.com/neobinary997/agent-foundry/issues/234) 验证新旧修订隔离。[#250](https://github.com/neobinary997/agent-foundry/issues/250) 的结果同时交给 [#235](https://github.com/neobinary997/agent-foundry/issues/235) 做审计对账、[#236](https://github.com/neobinary997/agent-foundry/issues/236) 做空库联通，最后由 [#237](https://github.com/neobinary997/agent-foundry/issues/237) 独立验收。

P2 仅允许调试指定草稿。至少一个真实飞书实例完成两轮对话，第二个实例及故障可用隔离替身。P4 验证正式实例跟随发布与回滚。P5 复验并发、重启、密钥故障和连接隔离。验收顺序见 [P2 手册](acceptance/p2.md)，具体依赖见各 Issue。

1. **拆分任务。** Issue 引用架构条款和手册编号，列出交付行为、关键反例及直接依赖。按 GitHub 的 `Blocked by` 核实前置成果。P1～P4 不将 P5 项设为前置。原 P1 的 #193、#198 随 P5-A 启动，#197 直接依赖 #192 验证基本禁留。
2. **固定范围。** P1～P4 只验手册正文列出的核心场景和本阶段回归。使用合成材料、公共入口和可控故障。拒绝场景确认原因、必要审计及无禁止的副作用。仅对明确要求的角色、后端或引擎分别验证，不自行扩展组合。P5-A 按[任务清单](acceptance/p5.md#p5-a)补齐能力与测试，P5-B 按原场景编号逐项展开全部适用变体。
3. **复用证据。** 同一提交、环境和配置已有可复核的自动化结果时，直接关联测试名和运行记录。阶段验收独立跑通跨任务主流程，不重复手工验证每个契约。证据只保留必要的脱敏字段，不上传正文、凭据、原生会话标识或工具载荷。
4. **工程检查与回归。** 保留格式、静态检查、严格类型、依赖方向和已有测试。按[架构第 8 节](architecture.md#sdk-regression)选择基线。P1 包含 [#200](https://github.com/neobinary997/agent-foundry/issues/200) 两条真实模型链路，P2 验真实飞书，P3～P4 验双 SDK、MCP 和 Skills 核心契约，P5 完整复验。默认离线执行，真实联调在独立开发环境进行。

<a id="decision"></a>

## 统一判定规则

| 场景结论 | 判定依据 | 对阶段的影响 |
|---|---|---|
| 通过 | 本阶段规定的观察值均符合预期，证据可复核。反例按预期被拒且无禁止的副作用也算通过 | 计入通过 |
| 失败 | 出现任一偏差，包括意外放行、越权、重复副作用、数据残留、状态错误、审计缺失或结果不稳定 | 阻断，记录复现路径和缺陷 |
| 未验证 | 未执行、缺少环境或前置、断言被跳过、未触发指定条件、仅有推断或证据不足 | 阻断，记录缺口和补验方法 |

**先判子场景，再判验收项，最后判阶段。** 任一下级失败则上级失败。没有失败但存在未验证则上级未验证。本阶段必验场景、工程检查和前置成果均通过，才能签收。P5 专属项不计入前期分母，也不能记为已通过。不得将失败或缺环境的当期必验项临时改为延期。发现越权、泄露、数据损坏、重复副作用或虚假成功时，当前阶段仍须阻断。阶段有失败时也要列出剩余未验证项。不能用通过率、Issue 关闭数或人工口头确认抵消缺口。

- 产品正确返回“不通过”或“证据不足”时，该反例可判通过。不能把产品的评测结论当作阶段验收结论。
- 修复后保留原失败记录，在新版本复跑原场景、正常对照、受影响的共用契约和上下游回归。数据模型、权限、运行路径或配置变化影响旧证据时，标出失效范围并补验。重复不稳定的用例须说明原因和修复验证，不能只保留成功的一次。
- 产品验收结论只适用于记录的版本与环境。P2 通过不授予普通调用权，P4 或 P5 的合成演练不证明任何具体 Agent 已取得正式发布资格。

<a id="record"></a>

## 验收记录模板

P1～P4 使用简表，一次运行可覆盖多个编号。开发任务只记录本次结果。阶段签收另附跨任务主流程记录。

```markdown
受验阶段、提交、手册版本、开发环境、前置记录和验收人

| 核心场景编号 | 操作或测试名 | 预期与实际 | 结论 | 脱敏记录或缺陷 |
|---|---|---|---|---|
| 编号 | 公共入口或测试名 | 观察结果与差异 | 未验证 | 待补 |

工程检查与联调结果、阶段结论、阻断项及复验结果
```

P5-B 使用下列完整模板，逐项关联 P5-A 交付。每次验收单独记录，正文和手册不维护动态完成状态。证据链接须能由获准的复核人打开。

```markdown
### 受验范围
- 阶段、代码提交、架构与手册修订、时间及验收人
- 开发环境、后端、SDK、模型编码、策略、合成数据批次
- 前置验收记录、关联 Issue、适用条件及验证入口

| 子场景及变体 | 操作与输入 | 预期 | 实际与记录 ID | 结论 | 脱敏证据或缺陷链接 |
|---|---|---|---|---|---|
| 编号 / 后端 / 身份 | 命令或点击路径 | 状态及副作用 | 实测数值和差异 | 未验证 | 待补 |

### 签收结论
- 计划变体总数、通过数、失败数、未验证数，核对总数
- 工程检查、阶段结论、阻断项及影响范围
- 修复版本、原失败记录、复验范围及结果、复核人和日期
```
