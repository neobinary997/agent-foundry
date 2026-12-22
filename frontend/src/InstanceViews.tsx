import { useLayoutEffect, useRef, type RefObject, type Dispatch, type SetStateAction } from 'react';
import { Link } from '@tanstack/react-router';
import { Button } from '@base-ui/react/button';
import { HugeiconsIcon } from '@hugeicons/react';
import { GridViewIcon, ListViewIcon, Search01Icon } from '@hugeicons/core-free-icons';
import type { components } from './api';
import { RefreshButton } from './ListControls';
import './instanceViews.css';

type Schema = components['schemas'];
type InstanceInfo = Schema['InstanceInfo'];
type ChannelFailure = Schema['ChannelFailure'];

export const failureText: Record<ChannelFailure, string> = {
  authentication: '连接认证失败，请核对应用凭据。',
  configuration: '渠道配置异常，请核对实例配置。',
  disconnected: '渠道连接已断开。',
};

const statusText: Record<Schema['ChannelStatus'], string> = {
  disabled: '已停用', connecting: '连接中', connected: '已连接', reconnecting: '重连中', failed: '连接失败',
};

function channelName(channel: string) {
  return channel === 'feishu' ? '飞书' : channel;
}

const modeText: Record<InstanceInfo['mode'], string> = { draft: '草稿' };

function Target({ item }: { item: InstanceInfo }) {
  return item.target ? <span><code title={item.target.agent_id}>{item.target.agent_id}</code><small>版本 {item.target.version}</small></span> : <span className="iv-muted">未绑定</span>;
}

function Status({ item }: { item: InstanceInfo }) {
  return <span className={'iv-status iv-' + item.status}>{statusText[item.status]}</span>;
}

type ListState = {
  search: string; setSearch: Dispatch<SetStateAction<string>>;
  status: string; setStatus: Dispatch<SetStateAction<string>>;
  cards: boolean; setCards: Dispatch<SetStateAction<boolean>>;
  position: RefObject<{ top: number; id?: string }>;
};

export function InstanceList({ items, busy, edit, refresh, listState }: {
  items: InstanceInfo[]; busy: boolean; edit: (item: InstanceInfo) => void; refresh: () => void; listState: ListState;
}) {
  const { search, setSearch, status, setStatus, cards, setCards, position } = listState;
  const viewport = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!viewport.current) return;
    viewport.current.scrollTop = position.current.top;
    if (position.current.id) viewport.current.querySelector<HTMLAnchorElement>(
      `a[data-instance-id="${CSS.escape(position.current.id)}"]`
    )?.focus({ preventScroll: true });
  }, [position]);
  const query = search.trim().toLowerCase();
  const filtered = items.filter(item =>
    (!status || item.status === status) &&
    (!query || [item.name, item.application_id, channelName(item.channel), item.channel].some(value => value.toLowerCase().includes(query))));
  return <section className="iv-list" aria-label="渠道实例列表">
    <div className="list-tools iv-tools">
      <label className="list-search">
        <HugeiconsIcon icon={Search01Icon} size={16} />
        <input type="search" aria-label="搜索实例名称或 App ID" placeholder="搜索名称或 App ID"
          value={search} onChange={e => { position.current = { top: 0 }; setSearch(e.target.value); }} />
      </label>
      <select aria-label="连接状态" value={status} onChange={e => { position.current = { top: 0 }; setStatus(e.target.value); }}>
        <option value="">全部状态</option>
        {Object.entries(statusText).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select>
      {(search || status) && <Button className="action" onClick={() => { position.current = { top: 0 }; setSearch(''); setStatus(''); }}>重置</Button>}
      <div className="iv-switch" role="group" aria-label="列表布局">
        <Button aria-label="表格视图" title="表格视图" aria-pressed={!cards} onClick={() => setCards(false)}>
          <HugeiconsIcon icon={ListViewIcon} size={16} />
        </Button>
        <Button aria-label="卡片视图" title="卡片视图" aria-pressed={cards} onClick={() => setCards(true)}>
          <HugeiconsIcon icon={GridViewIcon} size={16} />
        </Button>
      </div>
      <RefreshButton busy={busy} refresh={refresh} />
    </div>
    <div key={JSON.stringify([search, status, cards])} ref={viewport} className={cards ? 'iv-table-wrap iv-cards' : 'list-frame iv-table-wrap'}>
      <table className="iv-table">
        <thead><tr><th>实例 / 类型</th><th>App ID</th><th>目标</th><th>模式</th><th>期望状态</th><th>连接状态</th><th>操作</th></tr></thead>
        <tbody>{filtered.map(item => <tr key={item.instance_id}>
          <td><strong>{item.name}</strong><small>{channelName(item.channel)}</small></td>
          <td data-label="App ID"><code>{item.application_id}</code></td>
          <td data-label="目标"><Target item={item} /></td>
          <td data-label="模式">{modeText[item.mode]}</td>
          <td data-label="期望状态">{item.enabled ? '启用' : '停用'}</td>
          <td className="iv-connection"><Status item={item} />
            {item.failure && <small>{failureText[item.failure]}</small>}
          </td>
          <td><div className="list-actions iv-row-actions">
            <Link className="action" data-instance-id={item.instance_id}
              onClick={() => { position.current = { top: viewport.current?.scrollTop ?? 0, id: item.instance_id }; }}
              to="/channel-instances" search={{ instance_id: item.instance_id }}>详情</Link>
            <Button className="action" disabled={busy} onClick={() => edit(item)}>编辑</Button>
          </div></td>
        </tr>)}</tbody>
      </table>
      {!filtered.length && <p className="list-empty">{busy ? '正在读取…' : items.length ? '没有符合筛选条件的实例。' : '暂无渠道实例。点击「新增实例」开始配置。'}</p>}
    </div>
    {!!items.length && <p className="list-count" role="status">共 {filtered.length} 个实例</p>}
  </section>;
}

export function InstanceDetails({ item, busy, edit, run, refresh }: {
  item: InstanceInfo; busy: boolean; edit: (item: InstanceInfo) => void;
  run: (action: 'test' | 'enable' | 'disable' | 'reconnect') => void; refresh: () => void;
}) {
  return <section className="iv-details">
    <div className="iv-toolbar">
      <Link className="action" to="/channel-instances" search={{}}>返回实例列表</Link>
      <RefreshButton busy={busy} refresh={refresh} />
    </div>
    <div className="channel-box">
      <div className="iv-detail-heading"><h2>{item.name}</h2><Status item={item} /></div>
      <dl className="iv-fields">
        <div className="iv-wide"><dt>实例 ID</dt><dd><code>{item.instance_id}</code></dd></div>
        <div><dt>渠道类型</dt><dd>{channelName(item.channel)}</dd></div>
        <div><dt>App ID</dt><dd>{item.application_id}</dd></div>
        <div><dt>接入方式</dt><dd>{item.method === 'websocket' ? '长连接' : item.method}</dd></div>
        <div><dt>模式</dt><dd>{modeText[item.mode]}</dd></div>
        <div><dt>凭据</dt><dd>{item.credential_configured ? '已配置' : '未配置'}</dd></div>
        <div><dt>配置版本</dt><dd>{item.revision}</dd></div>
        <div><dt>期望状态</dt><dd>{item.enabled ? '启用' : '停用'}</dd></div>
        {item.failure && <div className="iv-wide"><dt>最近错误</dt><dd role="alert">{failureText[item.failure]}</dd></div>}
      </dl>
      {!item.target && <p className="iv-muted">请先绑定目标，再启用实例。</p>}
      <div className="iv-detail-actions">
        <Button className="action" disabled={busy} onClick={() => edit(item)}>编辑配置</Button>
        <Button className="action" disabled={busy} onClick={() => run('test')}>测试连接</Button>
        <Button className={item.enabled ? 'action danger-text' : item.target ? 'action primary' : 'action'} disabled={busy || (!item.enabled && !item.target)} onClick={() => run(item.enabled ? 'disable' : 'enable')}>{item.enabled ? '停用' : '启用'}</Button>
        <Button className={item.status === 'failed' ? 'action primary' : 'action'} disabled={busy || !item.enabled} onClick={() => run('reconnect')}>手动重连</Button>
      </div>
    </div>
  </section>;
}
