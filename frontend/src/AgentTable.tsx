import { useLayoutEffect, useRef, type RefObject } from 'react';
import { Link } from '@tanstack/react-router';
import { Button } from '@base-ui/react/button';
import { HugeiconsIcon } from '@hugeicons/react';
import { AiChat02Icon, PencilEdit02Icon, PlayCircleIcon } from '@hugeicons/core-free-icons';
import type { components } from './api';

type Agent = components['schemas']['AgentSummary'];

export type ListPosition = { top: number; agentId?: string };

export function AgentTable({ agents, debug, manage = false, position, clearSearch }: {
  agents: Agent[];
  debug: (agent: Agent) => void;
  manage?: boolean;
  position?: RefObject<ListPosition>;
  clearSearch?: () => void;
}) {
  const viewport = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const table = viewport.current;
    if (!table || !position) return;
    table.scrollTop = position.current.top;
    const previous = position.current.agentId;
    if (previous) {
      table.querySelector<HTMLAnchorElement>(`a[data-agent-id="${CSS.escape(previous)}"]`)?.focus({ preventScroll: true });
    }
  }, [position]);

  if (!agents.length) return <div className="list-empty">
    <HugeiconsIcon icon={AiChat02Icon} size={28} aria-hidden="true" />
    {clearSearch ? <>
      <p>没有符合搜索条件的 Agent。</p>
      <Button className="action" onClick={clearSearch}>清除搜索</Button>
    </> : <p>{manage ? '暂无 Agent。点击「新增 Agent」创建第一个草稿。' : '暂无获准试调的 Agent。'}</p>}
  </div>;

  return <>
    <div className="list-frame agents-table" ref={viewport}>
      <table aria-label={manage ? 'Agent 列表' : '获准试调的 Agent'}>
        <thead><tr>
          <th>Agent 名称</th><th>Agent ID</th><th>{manage ? '草稿版本' : '已授权版本'}</th><th>操作</th>
        </tr></thead>
        <tbody>{agents.map(agent => {
          const latest = agent.versions.length ? Math.max(...agent.versions) : undefined;
          return <tr key={agent.agent_id}>
            <th scope="row"><div className="agents-name">
              <span><HugeiconsIcon icon={AiChat02Icon} size={17} aria-hidden="true" /></span>
              {agent.name}
            </div></th>
            <td><code>{agent.agent_id}</code></td>
            <td>{latest && manage ? <><span className="agents-version">v{latest}</span><small>共 {agent.versions.length} 版</small></>
              : <span>{agent.versions.length} 个版本</span>}</td>
            <td><div className="list-actions">
              {manage && latest && <Link className="action" to="/agents" data-agent-id={agent.agent_id}
                onClick={() => {
                  if (position && viewport.current) position.current = { top: viewport.current.scrollTop, agentId: agent.agent_id };
                }}
                search={{ agent_id: agent.agent_id, version: latest }}>
                <HugeiconsIcon icon={PencilEdit02Icon} size={15} />编辑草稿
              </Link>}
              <Button className="action" disabled={!latest} onClick={() => debug(agent)}>
                <HugeiconsIcon icon={PlayCircleIcon} size={16} />试调
              </Button>
            </div></td>
          </tr>;
        })}</tbody>
      </table>
    </div>
    <p className="list-count" role="status">共 {agents.length} 个 Agent</p>
  </>;
}
