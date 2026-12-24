import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '../components/saas-ui/select'
import { FormDialog, FieldGroup, SwitchField } from '../components/saas-ui/form-dialog'
import { useEditor } from '../hooks/use-editor'
import type { ProviderView } from '../api/providers'
import { createModel, modelTypes, updateModel, type ModelType, type ModelView } from '../api/models'

type ModelDraft = {
  modelType: ModelType
  embeddingDimension: string
  maxInputTokens: string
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
    modelType: 'CHAT',
    embeddingDimension: '',
    maxInputTokens: '',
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
    modelType: item.modelType,
    embeddingDimension: item.embeddingDimension?.toString() ?? '',
    maxInputTokens: item.maxInputTokens?.toString() ?? '',
    modelCode: item.modelCode,
    displayName: item.displayName,
    contextWindow: item.modelType === 'CHAT' ? String(item.contextWindow) : '128000',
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
  const embedding = draft.modelType === 'EMBEDDING'

  function save() {
    if (!provider) return editor.setError('请选择所属厂商')
    if (!draft.modelCode.trim() || !draft.displayName.trim()) return editor.setError('请填写模型标识与展示名称')
    if (embedding && provider.protocol !== 'OPENAI') return editor.setError('向量化模型需使用 OpenAI 兼容协议')
    const payload = {
      providerId: provider.id, modelCode: draft.modelCode.trim(), displayName: draft.displayName.trim(),
      modelType: draft.modelType, enabled: draft.enabled,
      contextWindow: embedding ? undefined : Number(draft.contextWindow),
      maxOutputTokens: !embedding && draft.maxOutputTokens.trim() ? Number(draft.maxOutputTokens) : null,
      supportTools: !embedding && draft.supportTools,
      supportReasoning: !embedding && draft.supportReasoning,
      embeddingDimension: embedding ? Number(draft.embeddingDimension) : null,
      maxInputTokens: embedding ? Number(draft.maxInputTokens) : null,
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
              disabled: embedding && p.protocol !== 'OPENAI',
            }))} />
        </Label>}
        <Label><span>模型类型 *</span>
          <Select value={draft.modelType} required
            options={modelTypes.map((item) => ({ ...item, disabled: item.value === 'EMBEDDING' && provider?.protocol !== 'OPENAI' }))}
            onValueChange={(value) => setDraft({ ...draft, modelType: value as ModelType })} />
          <small>{provider?.protocol !== 'OPENAI' ? '此协议仅支持对话模型。' : embedding
            ? '用于知识库入库和检索，请填写模型实际返回的维度。' : '供 Agent 生成回答。'}</small>
        </Label>
        <div className='su-field-pair'>
          <Label><span>模型标识 *</span>
            <Input required maxLength={128} placeholder={embedding ? '例如 text-embedding-3-small' : '例如 deepseek-chat'} value={draft.modelCode}
              onChange={(event) => setDraft({ ...draft, modelCode: event.target.value })} />
            <small className='af-muted'>同一厂商下不可重复</small>
          </Label>
          <Label><span>展示名称 *</span>
            <Input required maxLength={128} placeholder={embedding ? '例如 知识库向量模型' : '例如 DeepSeek-V3'} value={draft.displayName}
              onChange={(event) => setDraft({ ...draft, displayName: event.target.value })} />
          </Label>
        </div>
        {embedding ? <div className='su-field-pair'>
          <Label><span>向量维度 *</span>
            <Input required type='number' min={1} max={16000} placeholder='例如 1536' value={draft.embeddingDimension}
              onChange={(event) => setDraft({ ...draft, embeddingDimension: event.target.value })} />
          </Label>
          <Label><span>单条最大输入 Token *</span>
            <Input required type='number' min={1} placeholder='例如 8192' value={draft.maxInputTokens}
              onChange={(event) => setDraft({ ...draft, maxInputTokens: event.target.value })} />
          </Label>
        </div> : <div className='su-field-pair'>
          <Label><span>上下文窗口 (Tokens) *</span>
            <Input required type='number' min={1024} step={1} value={draft.contextWindow}
              onChange={(event) => setDraft({ ...draft, contextWindow: event.target.value })} />
          </Label>
          <Label><span>默认最大输出 Token（可选）</span>
            <Input type='number' min={1} step={1} placeholder='留空跟随厂商默认' value={draft.maxOutputTokens}
              onChange={(event) => setDraft({ ...draft, maxOutputTokens: event.target.value })} />
          </Label>
        </div>}
      </FieldGroup>
      {!embedding && <FieldGroup title='模型能力'>
        <SwitchField label='支持工具调用' checked={draft.supportTools}
          onChange={(value) => setDraft({ ...draft, supportTools: value })} />
        <SwitchField label='支持推理过程输出' checked={draft.supportReasoning}
          onChange={(value) => setDraft({ ...draft, supportReasoning: value })} />
      </FieldGroup>}
      <SwitchField label='启用该模型' checked={draft.enabled} onChange={(value) => setDraft({ ...draft, enabled: value })} />
    </FormDialog>
  )
}
