import { Button } from '@base-ui/react/button';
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
  if (!mappings.length) {
    return <p className="mapping-empty">此实例暂无员工映射。点击「新增映射」关联飞书用户与内部员工。</p>;
  }
  return (
    <div className="mapping-list">
      <div className="mapping-list-head" aria-hidden="true">
        <span>飞书 open_id（脱敏）</span><span>内部员工</span><span>操作</span>
      </div>
      <ul aria-label="员工映射">
        {mappings.map(mapping => (
          <li className="mapping-list-row" key={mapping.mapping_id}>
            <div>
              <span className="mapping-list-label">飞书 open_id（脱敏）</span>
              <strong>{mapping.external_id_hint}</strong>
            </div>
            <div>
              <span className="mapping-list-label">内部员工</span>
              <span>{roles[mapping.account].name}</span>
              <small>{mapping.account}</small>
            </div>
            <div className="mapping-list-actions">
              <Button className="action" disabled={busy} aria-label={`编辑映射 ${mapping.external_id_hint}`}
                onClick={() => select('change', mapping)}>编辑</Button>
              <Button className="action" disabled={busy} aria-label={`解绑映射 ${mapping.external_id_hint}`}
                onClick={() => select('unbind', mapping)}>解绑</Button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
