# GitHub Issues

在 [neobinary997/OpsPilot](https://github.com/neobinary997/OpsPilot/issues) 管理规格、任务与进度。首次写入前用 `gh repo view --json nameWithOwner` 核对目标。先检索并复用已有 Issue，保留编号、验收记录和标题优先级。路线图见 [README](../../README.md#开发路线图)。

## 日常操作

- 列出任务用 `gh issue list --state open --limit 100 --json number,title,labels`。读取任务用 `gh issue view <编号> --json number,title,body,labels,comments,blockedBy`。
- 发布规格或任务用 `gh issue create --title "<标题>" --body-file <正文文件>`。沿用“前置依赖、目标、验收标准”的正文结构，验收项用复选框。标签见 [分诊映射](triage-labels.md)。
- 拆票时将子任务关联到原规格，用 `gh issue edit <父编号> --add-sub-issue <子编号>`。设置前置依赖用 `gh issue edit <后续编号> --add-blocked-by <前置编号>`。不支持原生关系时，在正文写明父任务和前置编号。
- 判断能否开工时同时核对原生依赖和已有正文中的“前置依赖”。逐个确认阻塞项已关闭，注意分阶段验收的范围。仅凭原生依赖为空不能判定旧任务可开工。
- 更新标签用 `gh issue edit <编号> --add-label <标签>` 或 `--remove-label`。保留无关标签。
- 获授权后用 `gh issue comment <编号> --body-file <文件>` 记录验证结果、关联提交、阻塞点和下一步。验收通过后先记录依据，再用 `gh issue close <编号>` 关闭。

**PRs as a request surface: no.** 外部 PR 不进入需求分诊队列。

## 交接与关闭

- 判断进度时核对远端分支、验收记录和当前工作区。代码已推送但验收仍有缺口时，保留开放状态并列出缺口。若后续决策改变原验收范围，先同步正文并在评论说明变化依据。
- 获授权后只勾选有证据的验收项。评论附提交链接、验证环境、复现命令、结果和未测范围。涉及本地独有数据时说明取得条件，不上传盲测内容或凭据。
- 关闭后回读状态，检查父任务和后续任务的原生依赖与正文。只同步实际完成的部分，前置任务完成不代表后续任务已经通过验收。

## Wayfinder

使用 `$wayfinder` 时，以带 `wayfinder:map` 标签的 Issue 记录目标、已定决策和待解问题。子任务按类型标记 `wayfinder:research`、`wayfinder:prototype`、`wayfinder:grilling` 或 `wayfinder:task`。按父任务顺序选择首个开放、无人领取且无阻塞的子任务，获授权后用 `gh issue edit <编号> --add-assignee @me` 领取。完成后将结论和链接回填父任务。
