import { useRef, useState, type FormEvent } from 'react';
import { Dialog } from '@base-ui/react/dialog';
import { Button } from '@base-ui/react/button';
import { AdminDialog } from './AdminDialog';
import type { components } from './api';

type Schema = components['schemas'];
type ChannelTypeInfo = Schema['ChannelTypeInfo'];
type InstanceInfo = Schema['InstanceInfo'];
type CreateInstance = Schema['CreateInstance'];
type UpdateInstance = Schema['UpdateInstance'];

const channelLabel = (channel: string) => channel === 'feishu' ? '飞书' : channel;
const methodLabel = (method: string) => method === 'websocket' ? '长连接' : method;

export function InstanceDialog({ types, item, busy, error, save, cancel }: {
  types: ChannelTypeInfo[];
  item?: InstanceInfo;
  busy: boolean;
  error: string;
  save: (data: CreateInstance | UpdateInstance) => void;
  cancel: () => void;
}) {
  const initial = types.length === 1 ? types[0] : undefined;
  const [channel, setChannel] = useState(item?.channel ?? initial?.channel ?? '');
  const [method, setMethod] = useState(item?.method ?? initial?.methods[0] ?? '');
  const nameInput = useRef<HTMLInputElement>(null);
  const [name, setName] = useState(item?.name ?? '');
  const [application, setApplication] = useState(item?.application_id ?? '');
  const [credentialsDirty, setCredentialsDirty] = useState(false);
  const [clearedFields, setClearedFields] = useState<string[]>([]);
  const dirty = credentialsDirty || name !== (item?.name ?? '') || application !== (item?.application_id ?? '') ||
    channel !== (item?.channel ?? initial?.channel ?? '') || method !== (item?.method ?? initial?.methods[0] ?? '');
  const type = types.find(entry => entry.channel === channel);

  function chooseChannel(value: string) {
    const next = types.find(entry => entry.channel === value);
    setChannel(value);
    setMethod(next?.methods[0] ?? '');
    setApplication('');
    setCredentialsDirty(false);
    setClearedFields([]);
  }

  function trackCredentials(form: HTMLFormElement) {
    setCredentialsDirty(Array.from(form.querySelectorAll<HTMLInputElement>('input[name]')).some(input => !!input.value));
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !type || !name.trim() || !method) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    const credentials: Record<string, string> = {};
    for (const field of type.fields) {
      if (field.name === 'application_id') continue;
      const value = String(data.get(field.name) ?? '');
      if (value) credentials[field.name] = value;
    }
    const cleared: string[] = [];
    for (const input of form.querySelectorAll<HTMLInputElement>('input[data-sensitive="true"]')) {
      if (input.value) cleared.push(input.name);
      input.value = '';
    }
    setClearedFields(cleared);
    trackCredentials(form);
    if (item) {
      save({ instance_id: item.instance_id, revision: item.revision, name: name.trim(), method, credentials });
    } else if (application.trim()) {
      save({ channel, application_id: application.trim(), name: name.trim(), method, credentials });
    }
  }

  return (
    <AdminDialog initialFocus={initial || item ? nameInput : undefined} drawer dirty={dirty} title={item ? '编辑实例' : '新增实例'} busy={busy} cancel={cancel}
      description={item ? '渠道类型和 App ID 不可修改。' : '新增的实例默认停用，绑定目标后可启用。'}>
      <form onSubmit={submit} autoComplete="off" onInput={event => trackCredentials(event.currentTarget)}>
        <fieldset disabled={busy} className="min-w-0">
          <label className="channel-field">渠道类型
            <select required disabled={!!item} value={channel} onChange={event => chooseChannel(event.target.value)}>
              {!initial && <option value="">请选择渠道类型</option>}
              {types.map(entry => <option key={entry.channel} value={entry.channel}>{channelLabel(entry.channel)}</option>)}
            </select>
          </label>
          <label className="channel-field">实例名称
            <input ref={nameInput} required value={name} onChange={event => setName(event.target.value)} />
          </label>
          {type?.fields.map(field => field.name === 'application_id'
            ? <label key={field.name} className="channel-field">{field.label}
                <input required readOnly={!!item} spellCheck={false} value={application}
                  onChange={event => setApplication(event.target.value)} />
              </label>
            : <label key={channel + field.name} className="channel-field">{field.label}
                <input name={field.name} type={field.sensitive ? 'password' : 'text'}
                  data-sensitive={field.sensitive ? 'true' : undefined}
                  autoComplete={field.sensitive ? 'new-password' : 'off'}
                  required={!item || clearedFields.includes(field.name)}
                  placeholder={item && !clearedFields.includes(field.name) ? '留空保留原值' : undefined} />
                {clearedFields.includes(field.name) && !busy
                  ? <span className="text-sm text-muted-foreground">出于安全考虑，已清空此项。重试前请重新输入。</span>
                  : item && field.sensitive && <span className="text-sm text-muted-foreground">填写后将替换原凭据。</span>}
              </label>)}
          {type && <label className="channel-field">接入方式
            <select required value={method} onChange={event => setMethod(event.target.value)}>
              {type.methods.map(value => <option key={value} value={value}>{methodLabel(value)}</option>)}
            </select>
          </label>}
        </fieldset>
        {error && <p className="mt-4" role="alert">{error}</p>}
        <div className="admin-footer">
          <Dialog.Close className="action" disabled={busy}>取消</Dialog.Close>
          <Button type="submit" className="action primary" disabled={busy || !type || !name.trim() || !method || !application.trim()}>
            {busy ? '保存中…' : '保存'}
          </Button>
        </div>
      </form>
    </AdminDialog>
  );
}
