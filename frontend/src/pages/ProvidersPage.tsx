import { useCallback, useState } from 'react'
import { Link } from 'react-router'
import { LockKeyhole } from 'lucide-react'
import { Identity, ManagementList } from '../components/management-list'
import { ProviderTestDrawer } from '../components/provider-test-drawer'
import { FieldGroup, FormDrawer, SwitchField } from '../components/saas-ui/form-drawer'
import { ListFilter } from '../components/saas-ui/list-controls'
import { useCollection } from '../hooks/use-collection'
import { useEditor } from '../hooks/use-editor'
import { useListQuery } from '../hooks/use-list-query'
import {
  createProvider, deleteProvider, listProviders, toggleProviderEnabled, updateProvider,
  type LlmProtocol, type ProviderView,
} from '../api/providers'

const protocols = [
  { value: 'OPENAI', label: 'OpenAI 兼容' },
  { value: 'ANTHROPIC', label: 'Anthropic' },
]

type ProviderDraft = {
  name: string
  protocol: LlmProtocol
  baseUrl: string
  apiKey: string
  extraHeadersJson: string
  clearExtraHeaders: boolean
  timeoutSeconds: string
  enabled: boolean
  remark: string
}

const EMPTY_DRAFT: ProviderDraft = {
  name: '',
  protocol: 'OPENAI',
  baseUrl: '',
  apiKey: '',
  extraHeadersJson: '',
  clearExtraHeaders: false,
  timeoutSeconds: '120',
  enabled: true,
  remark: '',
}

function toDraft(item: ProviderView): ProviderDraft {
  return {
    name: item.name,
    protocol: item.protocol,
    baseUrl: item.baseUrl,
    apiKey: '',
    extraHeadersJson: '',
    clearExtraHeaders: false,
    timeoutSeconds: String(item.timeoutSeconds),
    enabled: item.enabled,
    remark: item.remark ?? '',
  }
}

function parseExtraHeadersInput(raw: string): Record<string, string> | null {
  const trimmed = raw.trim()
  if (!trimmed) return null
  let parsed: unknown
  try {
    parsed = JSON.parse(trimmed)
  } catch {
    throw new Error('额外请求头必须为合法 JSON 对象，例如 {"X-Title":"AgentFoundry"}')
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('额外请求头必须为键值对 JSON 对象')
  }
  const result: Record<string, string> = {}
  for (const [k, v] of Object.entries(parsed as Record<string, unknown>)) {
    if (typeof v !== 'string') {
      throw new Error(`额外请求头 "${k}" 的值必须为字符串`)
    }
    if (k.trim()) {
      result[k.trim()] = v
    }
  }
  return result
}

export function ProvidersPage() {
  const query = useListQuery('protocol')
  const { keyword, protocol, enabled } = query.filters
  const data = useCollection(useCallback(
    (signal: AbortSignal) => listProviders({ keyword, protocol, enabled }, signal),
    [keyword, protocol, enabled],
  ))
  const editor = useEditor(EMPTY_DRAFT, toDraft, data.reload)
  const { draft, setDraft, editing } = editor
  const [testTarget, setTestTarget] = useState<ProviderView | null>(null)

  function save() {
    const name = draft.name.trim()
    const baseUrl = draft.baseUrl.trim()
    const apiKey = draft.apiKey.trim()
    if (!name) return editor.setError('请填写厂商名称')
    if (!baseUrl) return editor.setError('请填写 Base URL')
    if (!editing && !apiKey) return editor.setError('新建厂商时必须填写 API Key')
    let extraHeaders: Record<string, string> | null
    try {
      extraHeaders = draft.clearExtraHeaders ? null : parseExtraHeadersInput(draft.extraHeadersJson)
    } catch (error) {
      editor.setError(error instanceof Error ? error.message : '额外请求头格式不正确')
      return
    }

    const fields = {
      name, baseUrl, protocol: draft.protocol,
      timeoutSeconds: Number(draft.timeoutSeconds),
      enabled: draft.enabled,
      remark: draft.remark.trim() || null,
    }
    void editor.save(
      () => editing
        ? updateProvider(editing.id, {
            ...fields, apiKey: apiKey || undefined, extraHeaders: extraHeaders ?? undefined,
            clearExtraHeaders: draft.clearExtraHeaders,
          })
        : createProvider({ ...fields, apiKey, extraHeaders }),
      `已${editing ? '更新' : '创建'}厂商「${name}」`,
    )
  }

  return (
    <>
      <ManagementList
        title='模型厂商' noun='厂商' name={(item) => item.name}
        data={data} query={query} searchLabel='搜索厂商名称、地址或备注'
        filters={
          <ListFilter label='协议' value={protocol} options={protocols}
            onSelect={(value) => query.setFilter('protocol', value)} />
        }
        columns={[
          {
            id: 'name', label: '厂商名称', mobile: 'title',
            cell: (item) => <Identity name={item.name} note={item.remark} detail={item.baseUrl} />,
          },
          {
            id: 'protocol', label: '接口协议', width: '14%',
            cell: (item) => item.protocol === 'OPENAI' ? 'OpenAI 兼容' : 'Anthropic',
          },
          {
            id: 'credentials', label: '凭据', width: '16%',
            cell: (item) => (
              <span className='af-credentials'>
                <LockKeyhole size={13} aria-hidden='true' />
                {item.hasApiKey ? '已配置' : '未配置'}{item.hasExtraHeaders && ' · 含请求头'}
              </span>
            ),
          },
          {
            id: 'models', label: '挂载模型', width: '12%',
            cell: (item) => (
              <Link className='af-link-btn' to={`/models?providerId=${item.id}`}>
                {item.modelCount} 个模型
              </Link>
            ),
          },
        ]}
        emptyHint='添加厂商后，即可配置模型并测试连接。'
        create={() => editor.create()} edit={editor.edit}
        toggle={toggleProviderEnabled} remove={deleteProvider}
        deleteHint='此操作不可恢复。若厂商下仍有模型，请先解除关联。'
        extraAction={(item) => <button type='button' className='af-link-btn' onClick={() => setTestTarget(item)}>测试</button>}
        notice={editor.notice} setNotice={editor.setNotice}
      />

      <FormDrawer {...editor.drawer} title={editing ? `编辑厂商 · ${editing.name}` : '新建厂商'}
        labels={{ cancel: '取消', save: editing ? '保存修改' : '创建厂商', saving: '保存中...' }} onSave={save}>
        <FieldGroup title='基本信息'>
          <div className='su-field-pair'>
            <label>
              <span>厂商名称 *</span>
              <input required maxLength={64} placeholder='例如 DeepSeek' value={draft.name}
                onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
            </label>
            <label>
              <span>接口协议 *</span>
              <select value={draft.protocol}
                onChange={(event) => setDraft({ ...draft, protocol: event.target.value as LlmProtocol })}>
                {protocols.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
              </select>
            </label>
          </div>
          <label>
            <span>备注 <small>选填</small></span>
            <input maxLength={255} placeholder='例如，研发团队' value={draft.remark}
              onChange={(event) => setDraft({ ...draft, remark: event.target.value })} />
          </label>
        </FieldGroup>

        <FieldGroup title='连接配置'>
          <label>
            <span>Base URL *</span>
            <input type='url' required maxLength={512} value={draft.baseUrl}
              placeholder={draft.protocol === 'ANTHROPIC' ? 'https://api.anthropic.com' : 'https://api.deepseek.com'}
              onChange={(event) => setDraft({ ...draft, baseUrl: event.target.value })} />
            <small>可填写根域名或带 /v1 后缀的地址。</small>
          </label>
          <label>
            <span>API Key {editing ? '（留空则保持不变）' : '*'}</span>
            <input type='password' autoComplete='new-password' required={!editing}
              placeholder={editing ? `已保存（${editing.apiKeyMasked}）` : '输入厂商 API Key'}
              value={draft.apiKey} onChange={(event) => setDraft({ ...draft, apiKey: event.target.value })} />
          </label>
        </FieldGroup>

        <FieldGroup title='高级设置' summary={`超时 ${draft.timeoutSeconds || '—'} 秒${editing?.hasExtraHeaders ? ' · 已配置请求头' : ''}`}>
          <label>
            <span>请求超时（秒） *</span>
            <input type='number' required min={5} max={600} value={draft.timeoutSeconds}
              onChange={(event) => setDraft({ ...draft, timeoutSeconds: event.target.value })} />
          </label>
          <label>
            <span>额外请求头 JSON <small>选填，加密存储</small></span>
            <textarea rows={3} disabled={draft.clearExtraHeaders} placeholder='{"X-Title": "AgentFoundry"}'
              value={draft.extraHeadersJson} onChange={(event) => setDraft({ ...draft, extraHeadersJson: event.target.value })} />
            {editing?.hasExtraHeaders && <small>留空则保持不变，输入新 JSON 将覆盖已保存的请求头。</small>}
          </label>
          {editing?.hasExtraHeaders && (
            <SwitchField label='清空已保存的额外请求头' checked={draft.clearExtraHeaders}
              onChange={(clearExtraHeaders) => setDraft({ ...draft, clearExtraHeaders })} />
          )}
        </FieldGroup>
        <SwitchField label='启用厂商' checked={draft.enabled} onChange={(enabled) => setDraft({ ...draft, enabled })} />
      </FormDrawer>
      {testTarget && <ProviderTestDrawer key={testTarget.id} provider={testTarget} onClose={() => setTestTarget(null)} />}
    </>
  )
}
