import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '../components/saas-ui/select'
import { FormDialog, FieldGroup, SwitchField } from '../components/saas-ui/form-dialog'
import { useEditor } from '../hooks/use-editor'
import type { ProviderView } from '../api/providers'
import { createModel, updateModel, type ModelView } from '../api/models'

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

export function useModelEditor(reload: () => void) {
  const editor = useEditor(createEmptyDraft(''), toDraft, reload)
  return { ...editor, createFor: (provider: ProviderView) => editor.create(createEmptyDraft(String(provider.id))) }
}

export function ModelDialog({ editor, providers }: {
  editor: ReturnType<typeof useModelEditor>
  providers: ProviderView[]
}) {
  const { draft, setDraft, editing } = editor
  const provider = providers.find((item) => String(item.id) === draft.providerId)

  function save() {
    if (!provider) return editor.setError('请选择所属厂商')
    if (!draft.modelCode.trim() || !draft.displayName.trim()) return editor.setError('请填写模型标识与展示名称')
    const contextWindow = Number(draft.contextWindow)
    if (!Number.isInteger(contextWindow) || contextWindow < 1024) return editor.setError('上下文窗口需为不小于 1024 的整数')
    const maxOutputTokens = draft.maxOutputTokens.trim() ? Number(draft.maxOutputTokens) : null
    if (maxOutputTokens !== null && (!Number.isInteger(maxOutputTokens) || maxOutputTokens < 1)) return editor.setError('最大输出 Token 必须为正整数')
    const payload = {
      providerId: provider.id, modelCode: draft.modelCode.trim(), displayName: draft.displayName.trim(),
      contextWindow, maxOutputTokens, supportTools: draft.supportTools,
      supportReasoning: draft.supportReasoning, enabled: draft.enabled,
    }
    void editor.save(() => editing ? updateModel(editing.id, payload) : createModel(payload),
      '已' + (editing ? '更新' : '添加') + '模型「' + payload.displayName + '」')
  }

  return (
    <FormDialog {...editor.dialog} title={editing ? '编辑模型 · ' + editing.displayName : '新增模型 · ' + provider?.name}
      labels={{ cancel: '取消', save: editing ? '保存修改' : '创建模型', saving: '保存中...' }} onSave={save}>
      <FieldGroup title='模型信息'>
        {editing && <Label><span>所属厂商 *</span>
          <Select required value={draft.providerId} placeholder='请选择厂商'
            onValueChange={(providerId) => setDraft({ ...draft, providerId })}
            options={providers.map((p) => ({
              value: String(p.id), label: p.name + ' (' + p.protocol + ')' + (p.enabled ? '' : ' [已停用]'),
            }))} />
        </Label>}
        <div className='su-field-pair'>
          <Label><span>模型标识 *</span>
            <Input required maxLength={128} placeholder='例如 deepseek-chat' value={draft.modelCode}
              onChange={(event) => setDraft({ ...draft, modelCode: event.target.value })} />
            <small className='af-muted'>同一厂商下不可重复</small>
          </Label>
          <Label><span>展示名称 *</span>
            <Input required maxLength={128} placeholder='例如 DeepSeek-V3' value={draft.displayName}
              onChange={(event) => setDraft({ ...draft, displayName: event.target.value })} />
          </Label>
        </div>
        <div className='su-field-pair'>
          <Label><span>上下文窗口 (Tokens) *</span>
            <Input required type='number' min={1024} step={1} value={draft.contextWindow}
              onChange={(event) => setDraft({ ...draft, contextWindow: event.target.value })} />
          </Label>
          <Label><span>默认最大输出 Token（可选）</span>
            <Input type='number' min={1} step={1} placeholder='留空跟随厂商默认' value={draft.maxOutputTokens}
              onChange={(event) => setDraft({ ...draft, maxOutputTokens: event.target.value })} />
          </Label>
        </div>
      </FieldGroup>
      <FieldGroup title='模型能力'>
        <SwitchField label='支持工具调用' checked={draft.supportTools}
          onChange={(value) => setDraft({ ...draft, supportTools: value })} />
        <SwitchField label='支持推理过程输出' checked={draft.supportReasoning}
          onChange={(value) => setDraft({ ...draft, supportReasoning: value })} />
        <SwitchField label='启用该模型' checked={draft.enabled} onChange={(value) => setDraft({ ...draft, enabled: value })} />
      </FieldGroup>
    </FormDialog>
  )
}
