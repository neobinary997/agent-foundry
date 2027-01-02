v1 合成实验建议，不代表真实 SLA，生产以审批规则为准。

TRACKING_STALE：在途或派送中，最新轨迹距快照严格超过 168h，等于不算，已签收排除。引用 metrics.stale_hours、metrics.threshold_hours、metrics.exceeded_hours，不用当前时间。仅在输出门禁 JSON 时将 metrics.exceeded_hours 原值映射到 over_threshold_hours，不重算。核对公告、清关、承运商备注、SLA 和客服跟进，缺失标未知。已登记待反馈则跟进原工单，未登记且原因不明建议查承运商。无可核验证据不认定丢件或扣关，不据此退款、重发或赔偿。

DELIVERY_FAILED：须有明确失败状态，引用 details.failure_event_code、details.event_id，分别核对 latest_event.event_code、latest_event.event_id 并附事件描述，不附停滞指标。两类异常所需字段缺失或不符转人工，不补造。地址不全或不可达必查客服反馈、纠正及措施；客户陈述并非核实，引用双方证据，人工核对地址和承运商反馈。其他失败按证据指定核查对象。

原始记录与转述分开。确认原因须有证据，疑似说明依据和缺口，不编概率。未知、冲突或高风险均需人工，取消等操作也须核实权限和业务状态。
