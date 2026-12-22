import type { components } from './api';

export function time(value: string) {
  return new Date(value).toLocaleString('zh-CN', { hour12: false });
}

export const labels: Record<components['schemas']['HistoryRun']['status'] | 'DELTA', string> = {
  PENDING: '等待执行', RUNNING: '执行中', DELTA: '输出片段', COMPLETED: '已完成',
  FAILED: '失败', TIMEOUT: '超时', CANCELLED: '已取消',
};

export const stages: Record<NonNullable<components['schemas']['RunDetail']['failure_stage']>, string> = {
  queue: '排队', authorization: '授权', storage: '存储', engine: '引擎调用',
  verification: '验证', execution: '执行',
};

export function usageFacts(usage: components['schemas']['UsageStats'] | null) {
  return [
    ['输入 Token', usage?.input_tokens ?? '未知'],
    ['输出 Token', usage?.output_tokens ?? '未知'],
    ['调用次数', usage?.call_count ?? '未知'],
    ['费用', usage?.cost ? `${usage.cost.amount} ${usage.cost.currency}` : '未知'],
  ] as const;
}
