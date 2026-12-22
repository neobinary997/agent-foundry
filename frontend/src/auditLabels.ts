const actions: Record<string, string> = {
  'channel.enable': '启用渠道', 'channel.disable': '停用渠道', 'channel.reconnect': '重连渠道',
  'channel.test': '测试渠道', 'channel.create': '创建渠道', 'channel.read': '查看渠道',
  'channel.update': '更新渠道', 'channel.credential_replace': '替换渠道凭据',
  'channel.mapping_read': '查看员工映射', 'channel.mapping_bind': '绑定员工映射',
  'channel.mapping_change': '修改员工映射', 'channel.mapping_unbind': '解除员工映射',
  'channel.access': '访问渠道', 'agent.grant_read': '查看授权', 'agent.grant': '授予权限',
  'agent.revoke': '撤销权限', 'agent.create': '创建 Agent', 'agent.get': '查看 Agent',
  'draft.read': '查看草稿', 'draft.save': '保存草稿', 'draft.debug': '调试草稿',
  'session.list': '列出会话', 'session.messages': '查看会话消息', 'session.get': '查看会话',
  'session.runs': '查看会话执行记录', 'run.lookup': '查询执行', 'run.history': '查看执行历史',
  'run.events': '查看执行事件', 'run.get': '查看执行', 'run.wait': '等待执行',
  'run.cancel': '取消执行', 'run.execute': '执行', 'run.recover': '恢复执行',
  'run.submit': '提交执行', 'audit.read': '查询审计日志',
  'provider.test': '测试模型服务', 'provider.save': '保存模型服务', 'provider.read': '查看模型服务',
  'bot.bind': '绑定机器人', 'bot.resolve': '解析机器人',
};

const reasons: Record<string, string> = {
  disconnected: '连接已断开', unauthenticated: '尚未登录', permission_denied: '权限不足',
  queue_closed: '队列已关闭', cancelled: '已取消', run_timeout: '执行超时',
  queue_timeout: '排队超时', capacity_exceeded: '容量不足', invalid_input: '输入无效',
  invalid_config: '配置无效', storage_failure: '存储失败', not_found: '未找到目标',
  no_release: '没有已发布版本', conflict: '状态冲突', missing_instructions: '缺少指令',
  agent_disabled: 'Agent 已停用', history_unavailable: '历史记录不可用',
  reply_unavailable: '回复不可用', engine_failure: '引擎执行失败', executor_lost: '执行器已丢失',
  verification_failure: '验证失败', engine_unavailable: '引擎不可用', model_required: '需要模型',
  model_unavailable: '模型不可用', protocol_mismatch: '协议不匹配',
  handler_unavailable: '处理器不可用', capability_missing: '缺少能力',
};

export const actionLabel = (value: string) => actions[value] ?? value;
export const reasonLabel = (value: string) => reasons[value] ?? value;
