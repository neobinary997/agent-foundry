import type { components } from './api';

type ChannelOption = components['schemas']['ChannelOption'];

export function channelSearch(search: Record<string, unknown>): { instance_id?: string } {
  if (!Object.hasOwn(search, 'instance_id')) return {};
  const id = search.instance_id;
  return { instance_id: typeof id === 'string' ? id : '' };
}

export function selectedInstance(
  instances: ChannelOption[], requested?: string,
): ChannelOption | undefined {
  if (requested === undefined) return instances[0];
  if (requested === '') return undefined;
  return instances.find(instance => instance.instance_id === requested);
}

export function channelSummary(instances: components['schemas']['InstanceInfo'][]) {
  const counts = { enabled: 0, connected: 0, disabled: 0, connecting: 0 };
  const issues: components['schemas']['InstanceInfo'][] = [];
  for (const item of instances) {
    if (item.enabled) counts.enabled++;
    if (item.status === 'failed' || item.status === 'reconnecting') issues.push(item);
    else counts[item.status]++;
  }
  return { ...counts, issues };
}
