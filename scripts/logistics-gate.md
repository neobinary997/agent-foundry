# 物流 v1 离线验收

在仓库根目录运行 `node scripts/logistics-gate.mjs < .run/sample.json`。标准输入为一个 JSON 对象，包含 `report` 和 `calls`。通过时输出 `PASS` 并返回 0，失败时输出固定错误码并返回 1。运行 `node --test scripts/logistics-gate.test.mjs` 可复现手写样本及反例。

## 报告

按 v1 公开规则输出 `dataset_version`、`snapshot_at`、`summary` 和 `orders`。汇总字段为 `raw_records`、`unique_orders`、`duplicates`、`anomalies`。逐单字段为 `order_id`、`classification`、`recommended_action`、`requires_human_confirmation`、`evidence_event_ids`。

停滞订单须提供数值 `stale_hours` 和 `over_threshold_hours`，其他类别不得附带这两个停滞指标。配送失败须提供最新轨迹的 `event_code`。异常订单须标明 `reason_status`。停滞原因未知，填 `unknown`。配送失败有明确证据时填 `known`。有冲突时填 `conflict`。未知或冲突须转人工。正常订单省略原因字段。

验收端读取本地分页输入与独立标签，逐单核对分类、建议、证据和人工复核要求，按快照与最新轨迹重算专属指标。标签仅供验收程序读取。

## 调用记录

由验收侧从同一 Run 的完整调用记录按发起顺序生成 `calls`，保留被拦截与失败的调用。每条记录的 `id` 为步号和步内序号，如 `0-0` 表示显式加载，步内序号从 0 连续递增。第 0 步只允许加载技能，读取资源前必须加载。工具名按固定白名单映射为 `load_skill`、`read_skill_resource`、`list`、`detail` 或 `history`。列表、详情和历史须提供验收侧根据实际快照标识核实的 `snapshot_at`。详情及历史必须提供合成 `order_id`，其余调用省略该字段。

采集方须用实际注册表、授权配置与执行结果核实 `authorized`、`read_only`、`executed`、`error`，缺项或无法核实应判失败。报告中的自述不能作为调用记录。验收要求先列出异常，再查询各异常详情，客服历史按需读取。拒绝正常订单详情或历史、未知工具、写入、越权、拦截和错误。

程序检查输入记录的一致性。采集方负责保证调用记录完整、与报告同源，以及核实上游证据冲突和快照来源。若只有工具预览或无法核实授权，不能据此判定通过。
