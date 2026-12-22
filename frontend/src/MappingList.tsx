import { Button } from '@base-ui/react/button';
import { HugeiconsIcon } from '@hugeicons/react';
import { PencilEdit02Icon } from '@hugeicons/core-free-icons';
import type { components } from './api';
import './mappingList.css';

type Account = components['schemas']['Account'];
type EmployeeMapping = components['schemas']['EmployeeMapping'];

export function MappingList({ mappings, roles, busy, select }: {
  mappings: EmployeeMapping[];
  roles: Record<Account, { name: string }>;
  busy: boolean;
  select: (mode: 'change' | 'unbind', mapping: EmployeeMapping) => void;
}) {
  if (!mappings.length) return <div className="list-empty">
    <p>此实例暂无员工映射。点击「新增映射」关联飞书用户与内部员工。</p>
  </div>;
  return <>
    <div className="list-frame mapping-table">
      <table aria-label="员工映射">
        <thead><tr><th>飞书 open_id（脱敏）</th><th>内部员工</th><th>操作</th></tr></thead>
        <tbody>{mappings.map(mapping => <tr key={mapping.mapping_id}>
          <th scope="row"><code>{mapping.external_id_hint}</code></th>
          <td>{roles[mapping.account].name}<small>{mapping.account}</small></td>
          <td><div className="list-actions">
            <Button className="action list-link" disabled={busy} aria-label={`编辑映射 ${mapping.external_id_hint}`}
              onClick={() => select('change', mapping)}>
              <HugeiconsIcon icon={PencilEdit02Icon} size={15} />编辑
            </Button>
            <Button className="action list-danger" disabled={busy} aria-label={`解绑映射 ${mapping.external_id_hint}`}
              onClick={() => select('unbind', mapping)}>解绑</Button>
          </div></td>
        </tr>)}</tbody>
      </table>
    </div>
    <p className="list-count" role="status">共 {mappings.length} 条映射</p>
  </>;
}
