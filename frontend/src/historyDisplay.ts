import type { components } from './api';

export function time(value: string) {
  return new Date(value).toLocaleString('zh-CN', { hour12: false });
}

export const labels: Record<components['schemas']['HistoryRun']['status'] | 'DELTA', string> = {
  PENDING: '等待执行', RUNNING: '执行中', DELTA: '输出片段', COMPLETED: '已完成',
  FAILED: '失败', TIMEOUT: '超时', CANCELLED: '已取消',
};
