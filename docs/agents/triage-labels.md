# 分诊标签

| 技能角色 | GitHub 标签 | 含义 |
| --- | --- | --- |
| `needs-triage` | `needs-triage` | 等待维护者评估 |
| `needs-info` | `needs-info` | 等待反馈者补充信息 |
| `ready-for-agent` | `ready-for-agent` | 需求与验收标准明确，可由 Agent 实施 |
| `ready-for-human` | `ready-for-human` | 需要人工实施 |
| `wontfix` | `wontfix` | 已决定不处理 |

分诊状态与交付优先级、前置依赖分别维护。即使标记为 `ready-for-agent`，开工前仍须核对[前置任务](issue-tracker.md)。
