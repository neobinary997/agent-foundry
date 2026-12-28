import { useCallback, useState, type CSSProperties } from 'react'
import { ChevronRight, Cpu, LockKeyhole, Plus } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Hint } from '@/components/saas-ui/hint'
import { EnabledBadge, Identity, ManagementList, useRowActions } from '../components/management-list'
import { ProviderTestDialog } from '../components/provider-test-dialog'
import { Select } from '../components/saas-ui/select'
import { FieldGroup, FormDialog, SwitchField } from '../components/saas-ui/form-dialog'
import { ListFilter } from '../components/saas-ui/list-controls'
import { useListResult } from '../hooks/use-collection'
import { deleteModel, listModels, modelTypes, toggleModelEnabled, type ModelView } from '../api/models'
import { groupProviderModels } from '../utils/provider-models'
import { ModelDialog, useModelEditor } from './ModelDialog'
import './provider-models.css'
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

async function loadCatalog(signal: AbortSignal) {
  const [providers, models] = await Promise.all([listProviders({}, signal), listModels({}, signal)])
  return { providers, models }
}

type Group = ReturnType<typeof groupProviderModels>[number]

export function ProvidersPage() {
  const query = useListQuery('protocol', 'providerId', 'modelEnabled', 'modelType')
  const { protocol, providerId, modelEnabled, modelType } = query.filters
  const { data: catalog, ...result } = useListResult(loadCatalog)
  const providers = catalog?.providers ?? []
  const rows = groupProviderModels(providers, catalog?.models ?? [], query.filters)
  const data = { ...result, rows }
  const editor = useEditor(EMPTY_DRAFT, toDraft, data.reload)
  const { draft, setDraft, editing } = editor
  const [testTarget, setTestTarget] = useState<ProviderView | null>(null)
  const modelEditor = useModelEditor(data.reload)
  const modelActions = useRowActions<ModelView>({
    noun: '模型', name: (item) => item.displayName, data, edit: modelEditor.edit,
    toggle: toggleModelEnabled, remove: deleteModel, setNotice: modelEditor.setNotice,
    deleteHint: '此操作不可恢复。若模型已被 Agent 或知识库引用，请先解除绑定。',
  })
  const setNotice = useCallback((text: string) => {
    modelEditor.setNotice('')
    editor.setNotice(text)
  }, [modelEditor.setNotice, editor.setNotice])

  const filterKey = JSON.stringify(query.filters)
  const [expansion, setExpansion] = useState<{ key: string; overrides: Record<number, boolean> }>({ key: '', overrides: {} })
  const overrides = expansion.key === filterKey ? expansion.overrides : {}
  const isOpen = (item: Group) => overrides[item.id] ?? item.expand
  function toggleGroup(item: Group) {
    setExpansion({ key: filterKey, overrides: { ...overrides, [item.id]: !isOpen(item) } })
  }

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
        title='模型管理'
        subtitle='管理上游模型厂商、加密凭据及旗下的对话与向量化模型目录。'
        noun='厂商'
        name={(item) => item.name}
        data={data} detailError={modelActions} query={query} searchLabel='搜索厂商、模型名称或标识'
        filters={<>
          <ListFilter label='厂商' value={providerId}
            options={providers.map((p) => ({ value: String(p.id), label: p.name }))}
            onSelect={(value) => query.setFilter('providerId', value)} />
          <ListFilter label='协议' value={protocol} options={protocols}
            onSelect={(value) => query.setFilter('protocol', value)} />
          <ListFilter label='模型类型' value={modelType} options={modelTypes}
            onSelect={(value) => query.setFilter('modelType', value)} />
          <ListFilter label='模型状态' value={modelEnabled}
            options={[{ value: 'true', label: '模型已启用' }, { value: 'false', label: '模型已停用' }]}
            onSelect={(value) => query.setFilter('modelEnabled', value)} />
        </>}
        detail={(item) => isOpen(item) && (
          <section className='af-models' id={'models-' + item.id} aria-label={item.name + '的模型'}>
            <div className='af-models-bar'>
              <strong>{item.children.length ? '已配置模型' : '暂未配置模型'}</strong>
              {!item.enabled && <Badge variant='secondary' className='af-badge af-badge-warning'>厂商已停用</Badge>}
              <Button variant='outline' type='button' onClick={() => modelEditor.createFor(item)}>
                <Plus size={15} aria-hidden='true' />新增模型
              </Button>
            </div>
            {item.children.map((model) => (
              <div key={model.id} className='af-model-row af-well-item' data-disabled={!model.enabled}>
                <div className='af-model-title'>
                  <span
                    className='af-icon-badge'
                    data-size='sm'
                    style={{ '--badge-tone': model.modelType === 'EMBEDDING' ? 'var(--tone-blue)' : 'var(--tone-indigo)' } as CSSProperties}
                  >
                    <Cpu size={13} aria-hidden='true' />
                  </span>
                  <div>
                    <Hint text={model.displayName}><div className='af-name'>{model.displayName}</div></Hint>
                    <Hint text={model.modelCode}><div className='af-detail af-mono'>{model.modelCode}</div></Hint>
                  </div>
                </div>
                <div className='af-model-limits'>
                  {model.modelType === 'EMBEDDING' ? <>
                    <span>向量维度 {model.embeddingDimension}</span>
                    <span>最大输入 {model.maxInputTokens?.toLocaleString()}</span>
                  </> : <>
                    <span>上下文 {model.contextWindow.toLocaleString()}</span>
                    <span>最大输出 {model.maxOutputTokens?.toLocaleString() ?? '默认'}</span>
                  </>}
                </div>
                <div className='af-capabilities'>
                  {model.supportTools && <Badge variant='secondary' className='af-badge'>工具调用</Badge>}
                  {model.supportReasoning && <Badge variant='secondary' className='af-badge'>推理</Badge>}
                  <span className='af-muted'>{model.modelType === 'EMBEDDING' ? '向量化' : '对话'}</span>
                </div>
                <EnabledBadge enabled={model.enabled} />
                {modelActions.renderActions(model)}
              </div>
            ))}
          </section>
        )}
        columns={[
          {
            id: 'name', label: '厂商名称', mobile: 'title',
            cell: (item) => (
              <Button variant='ghost' type='button' className='af-provider-toggle' aria-expanded={isOpen(item)}
                aria-controls={isOpen(item) ? 'models-' + item.id : undefined}
                aria-label={(isOpen(item) ? '收起' : '展开') + item.name + '的模型'} onClick={() => toggleGroup(item)}>
                <ChevronRight size={16} aria-hidden='true' />
                <Identity tone='indigo' name={item.name} note={item.remark} detail={item.baseUrl} />
              </Button>
            ),
          },
          {
            id: 'protocol', label: '接口协议', width: '14%',
            cell: (item) => (
              <Badge variant='secondary' className='af-badge'>
                {item.protocol === 'OPENAI' ? 'OpenAI 兼容' : 'Anthropic'}
              </Badge>
            ),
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
            id: 'models', label: '模型数量', width: '12%',
            cell: (item) => (
              <Button variant='link' type='button' className='af-link-btn' aria-expanded={isOpen(item)} onClick={() => toggleGroup(item)}>
                {item.children.length !== item.modelCount ? item.children.length + ' / ' : ''}{item.modelCount} 个模型
              </Button>
            ),
          },
        ]}
        emptyHint='添加厂商后，即可配置模型并测试连接。'
        create={() => editor.create()} edit={editor.edit}
        toggle={toggleProviderEnabled} remove={deleteProvider}
        deleteHint='此操作不可恢复。请先删除厂商下的所有模型或将模型移至其他厂商。'
        extraAction={(item) => <Button variant='link' type='button' className='af-link-btn' onClick={() => setTestTarget(item)}>测试</Button>}
        notice={modelEditor.notice || editor.notice} setNotice={setNotice}
      />

      {modelActions.confirmation}
      {modelEditor.dialog.open && <ModelDialog editor={modelEditor} providers={providers} />}
      {editor.dialog.open && <FormDialog {...editor.dialog} title={editing ? `编辑厂商 · ${editing.name}` : '新建厂商'}
        labels={{ cancel: '取消', save: editing ? '保存修改' : '创建厂商', saving: '保存中...' }} onSave={save}>
        <FieldGroup title='基本信息'>
          <div className='su-field-pair'>
            <Label>
              <span>厂商名称 *</span>
              <Input required maxLength={64} placeholder='例如 DeepSeek' value={draft.name}
                onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
            </Label>
            <Label>
              <span>接口协议 *</span>
              <Select value={draft.protocol} options={protocols}
                onValueChange={(protocol) => setDraft({ ...draft, protocol: protocol as LlmProtocol })} />
            </Label>
          </div>
          <Label>
            <span>备注 <small>选填</small></span>
            <Input maxLength={255} placeholder='例如，研发团队' value={draft.remark}
              onChange={(event) => setDraft({ ...draft, remark: event.target.value })} />
          </Label>
        </FieldGroup>

        <FieldGroup title='连接配置'>
          <Label>
            <span>Base URL *</span>
            <Input type='url' required maxLength={512} value={draft.baseUrl}
              placeholder={draft.protocol === 'ANTHROPIC' ? 'https://api.anthropic.com' : 'https://api.deepseek.com'}
              onChange={(event) => setDraft({ ...draft, baseUrl: event.target.value })} />
            <small>可填写根域名或带 /v1 后缀的地址。</small>
          </Label>
          <Label>
            <span>API Key {editing ? '（留空则保持不变）' : '*'}</span>
            <Input type='password' autoComplete='new-password' required={!editing}
              placeholder={editing ? `已保存（${editing.apiKeyMasked}）` : '输入厂商 API Key'}
              value={draft.apiKey} onChange={(event) => setDraft({ ...draft, apiKey: event.target.value })} />
          </Label>
        </FieldGroup>

        <FieldGroup title='高级设置' summary={`超时 ${draft.timeoutSeconds || '—'} 秒${editing?.hasExtraHeaders ? ' · 已配置请求头' : ''}`}>
          <Label>
            <span>请求超时（秒） *</span>
            <Input type='number' required min={5} max={600} value={draft.timeoutSeconds}
              onChange={(event) => setDraft({ ...draft, timeoutSeconds: event.target.value })} />
          </Label>
          <Label>
            <span>额外请求头 JSON <small>选填，加密存储</small></span>
            <Textarea rows={3} disabled={draft.clearExtraHeaders} placeholder='{"X-Title": "AgentFoundry"}'
              value={draft.extraHeadersJson} onChange={(event) => setDraft({ ...draft, extraHeadersJson: event.target.value })} />
            {editing?.hasExtraHeaders && <small>留空则保持不变，输入新 JSON 将覆盖已保存的请求头。</small>}
          </Label>
          {editing?.hasExtraHeaders && (
            <SwitchField label='清空已保存的额外请求头' checked={draft.clearExtraHeaders}
              onChange={(clearExtraHeaders) => setDraft({ ...draft, clearExtraHeaders })} />
          )}
        </FieldGroup>
        <SwitchField label='启用厂商' checked={draft.enabled} onChange={(enabled) => setDraft({ ...draft, enabled })} />
      </FormDialog>}
      {testTarget && <ProviderTestDialog key={testTarget.id} provider={testTarget} onClose={() => setTestTarget(null)} />}
    </>
  )
}
