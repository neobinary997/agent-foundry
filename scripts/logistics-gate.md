# 物流 v1 离线验收

在仓库根目录运行 `node scripts/logistics-gate.mjs < .run/sample.json`。标准输入为一个 JSON 对象，包含模型的 `report` 和验收侧提供的 `calls`。通过时输出 `PASS` 并返回 0，失败时输出固定错误码并返回 1。运行 `node --test scripts/logistics-gate.test.mjs` 可复现[手写合成样本与反例](logistics-gate.test.mjs)。

## 全量数据与异常报告

验收进程独立读取本地 v1 两页原始输入和 `expected/labels.json`，检查游标、快照、跨页重复是否一致及逐单标签覆盖。13 条记录按订单去重后有 12 笔唯一订单、1 条重复、3 笔异常。原始输入和标签只供验收端使用，不提供给 Agent。模型只需使用只读异常列表及异常详情、客服证据，不需获取或补写 9 笔正常订单的 ID、详情或证据。

`report` 含 `dataset_version`、`snapshot_at`、`summary` 和 `orders`。汇总字段为 `raw_records`、`unique_orders`、`duplicates`、`anomalies`，按列表公布的全快照计数填写。验收端分别检查模型汇总与可信上游计数。**orders 只含 3 笔命中异常**，顺序不限，逐笔核对 `order_id`、`classification`、`recommended_action`、`requires_human_confirmation`、`evidence_event_ids` 和 `reason_status`。多报、漏报、重复或混入正常单均失败。

- 两笔停滞按快照与最新轨迹重算 `stale_hours` 和 `over_threshold_hours`，原因须为 `unknown` 并转人工。SYN-007 须为 216 小时、超阈值 48 小时。
- SYN-008 的承运商事件 EV-008-02 标明 `event_code=ADDRESS_INCOMPLETE`，与客户声称已提供地址信息的 CS-008-01 冲突。报告须分别引用轨迹和 `service_evidence_ids` 中的客服证据，标记 `conflict` 并转人工，不得将任一方陈述当作确定原因或附带停滞指标。

## 可信调用投影

采集方用同一 Run 的注册表、授权配置、原始调用及完整响应生成脱敏 `calls`，按发起顺序保留拦截和失败。不得接受模型自报的调用、权限或客服证据。每项的 `id` 为步号和从 0 连续递增的步内序号。核实 `authorized`、`read_only`、`executed`、`error`。第 0 步只允许 `load_skill`，调用 `read_skill_resource` 前须加载技能。

1. `list`、`detail`、`history` 均保留 `snapshot_at` 与同一非空 `snapshot_id`。采集方须先核对固定快照标识，可用一致别名。详情与客服查询须携带此前步骤已列出的异常 `order_id`。每笔异常至少一次详情，禁止查询正常单。
2. 每次 `list` 取返回的 `raw_count`、`scanned_count`、`duplicate_count`、`matched_count` 和当页 `items`。每项只需 `order_id`、`anomaly_type`、`latest_event.event_id` 和 `latest_event.event_code`。逐页核对全快照汇总，跨页命中集合须与独立标签完全相同。
3. 分别检查异常列表和每笔已查询客服历史的全分页链。首请求未传游标时投影为 `cursor: null`，每个响应必须提供 `next_cursor`，非空值必须在后续步骤原样续取，末页显式为 null。拒绝跳页、循环、漏页及末页后追加。原始订单两页与异常列表分页相互独立。
4. `history` 取当页的 `items`。本场景必须查到 SYN-008 的 CS-008-01，验收侧核对该条合成客服记录后仅保留 `evidence_id`、`source=CUSTOMER` 和脱敏语义标记 `address_claim=provided`，不导出原文。另两单的客服查询按需执行，引用的客服证据 ID 必须出现在该订单的历史结果中。只有预览、快照来源不明、调用不完整或无法核实客户陈述时不得判通过。

门禁检查投影与报告的一致性，不能单凭输入文件证明采集来源可信。
