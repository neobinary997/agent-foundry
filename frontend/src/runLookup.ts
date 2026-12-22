import type { Client } from 'openapi-fetch';
import type { components, paths } from './api';

type Schema = components['schemas'];

export async function loadExecution(
  client: Client<paths>, requestId: string, signal: AbortSignal,
  check: (response: Response, error?: Schema['Error']) => void,
) {
  async function lookup() {
    const result = await client.POST('/api/history/lookup', { body: { request_id: requestId }, signal });
    if (result.response.status === 403 && result.error) {
      throw new Error('记录不存在或当前账号无权访问。查询请求 ID ' + result.error.request_id);
    }
    check(result.response, result.error);
    if (!result.data) throw new Error('无法读取执行详情。');
    return result.data;
  }

  const execution = await lookup();
  const events: Schema['HistoryEvent'][] = [];
  let after = 0;
  do {
    const page = await client.POST('/api/history/events', {
      body: { run_id: execution.run.run_id, after_sequence: after }, signal,
    });
    check(page.response, page.error);
    if (!page.data) throw new Error('无法读取执行事件。');
    events.push(...page.data.events);
    after = page.data.next_after ?? 0;
  } while (after);
  // 读取事件期间可能刚好结束，终态、失败原因和用量要取自同一轮执行。
  const last = events.at(-1)?.kind;
  if (last && last !== execution.run.status && ['COMPLETED', 'FAILED', 'CANCELLED', 'TIMEOUT'].includes(last)) {
    return { execution: await lookup(), events };
  }
  return { execution, events };
}
