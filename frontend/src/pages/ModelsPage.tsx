import { useCallback } from 'react'
import { Link } from 'react-router'
import { Identity, ManagementList } from '../components/management-list'
import { FormDrawer, FieldGroup, SwitchField } from '../components/saas-ui/form-drawer'
import { ListFilter } from '../components/saas-ui/list-controls'
import { type Column } from '../components/saas-ui/data-list-page'
import { useCollection } from '../hooks/use-collection'
import { useListQuery } from '../hooks/use-list-query'
import { useEditor } from '../hooks/use-editor'
import { listProviders } from '../api/providers'
import { createModel, deleteModel, listModels, toggleModelEnabled, updateModel, type ModelView } from '../api/models'

type ModelDraft = {
  providerId: string
  modelCode: string
  displayName: string
  contextWindow: string
  maxOutputTokens: string
  supportTools: boolean
  supportReasoning: boolean
  enabled: boolean
}

function createEmptyDraft(defaultProviderId: string): ModelDraft {
  return {
    providerId: defaultProviderId,
    modelCode: '',
    displayName: '',
    contextWindow: '128000',
    maxOutputTokens: '',
    supportTools: true,
    supportReasoning: false,
    enabled: true,
  }
}

function toDraft(item: ModelView): ModelDraft {
  return {
    providerId: String(item.providerId),
    modelCode: item.modelCode,
    displayName: item.displayName,
    contextWindow: String(item.contextWindow),
    maxOutputTokens: item.maxOutputTokens != null ? String(item.maxOutputTokens) : '',
    supportTools: item.supportTools,
    supportReasoning: item.supportReasoning,
    enabled: item.enabled,
  }
}

const loadProviders = (signal: AbortSignal) => listProviders({}, signal)

export function ModelsPage() {
  const query = useListQuery('providerId')
  const { keyword, enabled, providerId } = query.filters
  const data = useCollection(useCallback(
    (signal: AbortSignal) => listModels({ providerId, keyword, enabled }, signal),
    [providerId, keyword, enabled],
  ))
  const providers = useCollection(loadProviders)
  const editor = useEditor(createEmptyDraft(''), toDraft, data.reload)
  const { draft, setDraft, editing } = editor

  function create() {
    const selected = providers.rows.find((provider) => String(provider.id) === providerId)
    editor.create(createEmptyDraft(String(selected?.id ?? providers.rows[0]?.id ?? '')))
  }

  function save() {
    const id = Number(draft.providerId)
    if (!Number.isInteger(id) || id <= 0) return editor.setError('请选择所属厂商')
    if (!draft.modelCode.trim() || !draft.displayName.trim()) return editor.setError('请填写模型标识与展示名称')
    const contextWindow = Number(draft.contextWindow)
    if (!Number.isInteger(contextWindow) || contextWindow < 1024) return editor.setError('上下文窗口需为不小于 1024 的整数')
    const maxOutputTokens = draft.maxOutputTokens.trim() ? Number(draft.maxOutputTokens) : null
    if (maxOutputTokens !== null && (!Number.isInteger(maxOutputTokens) || maxOutputTokens < 1)) return editor.setError('最大输出 Token 必须为正整数')
    const payload = {
      providerId: id, modelCode: draft.modelCode.trim(), displayName: draft.displayName.trim(),
      contextWindow, maxOutputTokens, supportTools: draft.supportTools,
      supportReasoning: draft.supportReasoning, enabled: draft.enabled,
    }
    void editor.save(() => editing ? updateModel(editing.id, payload) : createModel(payload),
      '已' + (editing ? '更新' : '添加') + '模型「' + payload.displayName + '」')
  }

  const columns: Column<ModelView>[] = [
    { id: 'name', label: '模型名称 / 标识', mobile: 'title',
      cell: (item) => <Identity name={item.displayName} detail={item.modelCode} /> },
    { id: 'provider', label: '所属厂商', width: '16%',
      cell: (item) => <div>
        <div className='af-truncate' title={item.providerName ?? '#' + item.providerId}>{item.providerName ?? '#' + item.providerId}</div>
        {item.providerProtocol && <span className='af-detail'>{item.providerProtocol === 'OPENAI' ? 'OpenAI 兼容' : 'Anthropic'}</span>}
        {!item.providerEnabled && <span className='af-badge af-badge-warning'>厂商已停用</span>}
      </div> },
    { id: 'window', label: '上下文 / 最大输出', width: '19%',
      cell: (item) => <span className='af-mono'>{item.contextWindow.toLocaleString()} / {item.maxOutputTokens?.toLocaleString() ?? '默认'}</span> },
    { id: 'capabilities', label: '能力支持', width: '18%',
      cell: (item) => <div className='af-capabilities'>
        {item.supportTools && <span className='af-badge'>工具调用</span>}
        {item.supportReasoning && <span className='af-badge'>推理</span>}
        {!item.supportTools && !item.supportReasoning && <span className='af-muted'>纯对话</span>}
      </div> },
  ]

  return <>
    <ManagementList title='模型列表' noun='模型' name={(item) => item.displayName}
      data={data} options={providers} query={query} columns={columns}
      searchLabel='搜索模型标识或展示名称'
      filters={<ListFilter label='厂商' value={providerId}
        options={providers.rows.map((p) => ({ value: String(p.id), label: p.name }))}
        onSelect={(value) => query.setFilter('providerId', value)} />}
      prerequisite={!providers.loading && !providers.error && !providers.rows.length
        ? <Link className='af-link-btn' to='/providers'>请先创建模型厂商</Link> : undefined}
      emptyHint='在厂商下添加模型供 Agent 绑定。'
      create={create} edit={editor.edit} toggle={toggleModelEnabled} remove={deleteModel}
      deleteHint='此操作不可恢复。若该模型正被 Agent 绑定引用，系统将拒绝删除。'
      notice={editor.notice} setNotice={editor.setNotice} />
    <FormDrawer {...editor.drawer} title={editing ? '编辑模型 · ' + editing.displayName : '新建模型'}
      labels={{ cancel: '取消', save: editing ? '保存修改' : '创建模型', saving: '保存中...' }} onSave={save}>
      <FieldGroup title='模型信息'>
        <label><span>所属厂商 *</span>
          <select required value={draft.providerId} onChange={(event) => setDraft({ ...draft, providerId: event.target.value })}>
            <option value=''>请选择厂商</option>
            {providers.rows.map((p) => <option key={p.id} value={String(p.id)}>{p.name} ({p.protocol}){p.enabled ? '' : ' [已停用]'}</option>)}
          </select>
        </label>
        <label><span>模型标识 *</span>
          <input required maxLength={128} placeholder='例如 deepseek-chat' value={draft.modelCode}
            onChange={(event) => setDraft({ ...draft, modelCode: event.target.value })} />
          <small className='af-muted'>同一厂商下不可重复</small>
        </label>
        <label><span>展示名称 *</span>
          <input required maxLength={128} placeholder='例如 DeepSeek-V3' value={draft.displayName}
            onChange={(event) => setDraft({ ...draft, displayName: event.target.value })} />
        </label>
        <div className='su-field-pair'>
          <label><span>上下文窗口 (Tokens) *</span>
            <input required type='number' min={1024} step={1} value={draft.contextWindow}
              onChange={(event) => setDraft({ ...draft, contextWindow: event.target.value })} />
          </label>
          <label><span>默认最大输出 Token（可选）</span>
            <input type='number' min={1} step={1} placeholder='留空跟随厂商默认' value={draft.maxOutputTokens}
              onChange={(event) => setDraft({ ...draft, maxOutputTokens: event.target.value })} />
          </label>
        </div>
      </FieldGroup>
      <FieldGroup title='模型能力'>
        <SwitchField label='支持工具调用' checked={draft.supportTools}
          onChange={(value) => setDraft({ ...draft, supportTools: value })} />
        <SwitchField label='支持推理过程输出' checked={draft.supportReasoning}
          onChange={(value) => setDraft({ ...draft, supportReasoning: value })} />
        <SwitchField label='启用该模型' checked={draft.enabled} onChange={(value) => setDraft({ ...draft, enabled: value })} />
      </FieldGroup>
    </FormDrawer>
  </>
}
