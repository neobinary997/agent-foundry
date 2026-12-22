import { useState, type FormEvent } from 'react';
import { Button } from '@base-ui/react/button';
import { Dialog } from '@base-ui/react/dialog';
import type { components } from './api';

type Schema = components['schemas'];
type Account = Schema['Account'];

export type MappingSelection =
  | { mode: 'bind' }
  | { mode: 'change' | 'unbind'; mapping: Schema['EmployeeMapping'] };

export type MappingChange =
  | { mode: 'bind'; external_id: string; account: Account }
  | { mode: 'change'; mapping_id: string; account: Account }
  | { mode: 'unbind'; mapping_id: string };

const titles = { bind: '新增映射', change: '编辑映射', unbind: '解绑映射' };
const actions = { bind: '新增', change: '保存修改', unbind: '确认解绑' };

export function MappingDialog({
  instance, accounts, roles, selection, busy, cancel, save, error,
}: {
  instance: Schema['ChannelOption'];
  accounts: Account[];
  roles: Record<Account, { name: string }>;
  selection: MappingSelection;
  busy: boolean;
  cancel: () => void;
  save: (change: MappingChange) => void;
  error: string;
}) {
  const [target, setTarget] = useState<Account | ''>('');
  const { mode } = selection;
  const current = selection.mode === 'bind' ? undefined : selection.mapping;
  const unbind = mode === 'unbind';

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (selection.mode === 'bind') {
      const external_id = String(new FormData(event.currentTarget).get('external_id') ?? '').trim();
      if (external_id && target) save({ mode: 'bind', external_id, account: target });
    } else if (selection.mode === 'unbind') {
      save({ mode: 'unbind', mapping_id: selection.mapping.mapping_id });
    } else if (target && target !== selection.mapping.account) {
      save({ mode: 'change', mapping_id: selection.mapping.mapping_id, account: target });
    }
  }

  return (
    <Dialog.Root open onOpenChange={open => { if (!open && !busy) cancel(); }}>
      <Dialog.Portal>
        <Dialog.Backdrop className="fixed inset-0 z-40 bg-black/50" />
        <Dialog.Popup className="mapping-dialog">
          <Dialog.Title className="text-lg font-semibold">{titles[mode]}</Dialog.Title>
          <Dialog.Description className="mt-2 text-sm text-muted-foreground">
            {unbind ? '解绑后，该飞书用户将无法再通过此实例以当前员工身份访问。'
              : '将此实例下的飞书用户关联到内部员工，不改变员工权限。'}
          </Dialog.Description>
          <dl className="mapping-summary">
            <dt>渠道实例</dt><dd>{instance.name}</dd>
            <dt>实例 ID</dt><dd><code>{instance.instance_id}</code></dd>
            {current && <>
              <dt>飞书 open_id</dt><dd>{current.external_id_hint}</dd>
              <dt>当前员工</dt><dd>{roles[current.account].name} · {current.account}</dd>
            </>}
          </dl>
          <form onSubmit={submit} autoComplete="off">
            {mode === 'bind' && <label className="channel-field">飞书 open_id
              <input required name="external_id" pattern="\S+" title="请输入不含空格的飞书 open_id"
                placeholder="输入已核实的 open_id" autoComplete="off" spellCheck={false} disabled={busy} />
            </label>}
            {!unbind && <label className="channel-field">{current ? '目标员工' : '内部员工'}
              <select required value={target} disabled={busy}
                onChange={event => setTarget(accounts.find(id => id === event.target.value) ?? '')}>
                <option value="">请选择员工</option>
                {accounts.filter(id => id !== current?.account).map(id =>
                  <option key={id} value={id}>{roles[id].name} · {id}</option>)}
              </select>
            </label>}
            {error && <p className="mt-4" role="alert">{error}</p>}
            <div className="mt-6 flex flex-wrap justify-end gap-2">
              <Button type="button" className="action" disabled={busy} onClick={cancel}>取消</Button>
              <Button type="submit" className={unbind ? 'action mapping-danger' : 'action primary'}
                disabled={busy || (!unbind && !target)}>
                {busy ? '提交中…' : actions[mode]}
              </Button>
            </div>
          </form>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
