import { useState } from 'react'
import { ChunkingFields } from '../components/chunking-fields'
import { ConfirmDialog } from '../components/saas-ui/confirm-dialog'
import { changedSettings, chunkDraft, chunkSettings, validateChunks } from '../utils/chunking'
import { Link } from 'react-router'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { FieldGroup, FormDialog, SwitchField } from '../components/saas-ui/form-dialog'
import { Select } from '../components/saas-ui/select'
import { useCollection } from '../hooks/use-collection'
import { useEditor } from '../hooks/use-editor'
import { listModels } from '../api/models'
import { saveKnowledgeBase, type KnowledgeBase } from '../api/knowledge'

const loadModels = (signal: AbortSignal) => listModels({ modelType: 'EMBEDDING' }, signal)

function toDraft(base: KnowledgeBase) {
  return {
    name: base.name, description: base.description ?? '', embeddingModelId: String(base.embeddingModelId),
    ...chunkDraft(base), enabled: base.enabled,
  }
}

export function useBaseEditor(reload: () => void) {
  return useEditor({
    name: '', description: '', embeddingModelId: '', ...chunkDraft(), enabled: true,
  }, toDraft, reload)
}

export function KnowledgeBaseDialog({ editor }: { editor: ReturnType<typeof useBaseEditor> }) {
  const models = useCollection(loadModels)
  const { draft, setDraft, editing } = editor
  const rebuilding = !!editing?.pendingModelId
  const [confirm, setConfirm] = useState(false)
  const settings = chunkSettings(draft, Number(draft.embeddingModelId))
  const maxInputTokens = models.rows.find((model) => model.id === settings.embeddingModelId)?.maxInputTokens
  const willRebuild = !!editing && editing.documentCount > 0 && changedSettings(editing, settings)
  const available = models.rows.some((model) => model.enabled && model.providerEnabled)

  function save() {
    const name = draft.name.trim()
    if (!name) return editor.setError('请填写知识库名称')
    if (!draft.embeddingModelId) return editor.setError('请选择向量模型')
    const invalid = validateChunks(draft, maxInputTokens)
    if (invalid) return editor.setError(invalid)
    if (willRebuild && !confirm) return setConfirm(true)
    setConfirm(false)
    void editor.save(() => saveKnowledgeBase(editing, {
      name, description: draft.description.trim() || null, enabled: draft.enabled,
      ...settings,
    }), willRebuild ? '已提交整库重建' : (editing ? '已更新' : '已创建') + '知识库「' + name + '」')
  }

  return <>
    <FormDialog {...editor.dialog} title={editing ? '编辑知识库 · ' + editing.name : '新建知识库'}
      saveDisabled={rebuilding || models.loading || !!models.error || (!available && !editing)}
      error={editor.dialog.error || models.error}
      labels={{ cancel: '取消', save: willRebuild ? '保存并重建' : editing ? '保存修改' : '创建知识库', saving: '保存中…' }} onSave={save}>
      <FieldGroup title='基本信息'>
        <Label><span>知识库名称 *</span>
          <Input required maxLength={64} value={draft.name} placeholder='例如，产品使用手册'
            onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
        </Label>
        <Label><span>描述 <small>选填</small></span>
          <Textarea maxLength={500} value={draft.description} rows={2} placeholder='说明知识库的内容和用途'
            onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
        </Label>
      </FieldGroup>
      <FieldGroup title='向量化与分片'>
        <Label><span>向量模型 *</span>
          <Select required value={draft.embeddingModelId} placeholder={models.loading ? '正在加载…' : '请选择向量模型'}
            onValueChange={(embeddingModelId) => setDraft({ ...draft, embeddingModelId })}
            options={models.rows.map((model) => ({
              value: String(model.id),
              label: [model.providerName, model.displayName, model.embeddingDimension + ' 维'].join(' / ')
                + (model.enabled && model.providerEnabled ? '' : ' [已停用]'),
              disabled: !model.enabled || !model.providerEnabled,
            }))} />
          <small>文档内容和检索问题会发送给所选向量模型。</small>
        </Label>
        {!available && !models.loading && !models.error && <span className='af-muted'>
          暂无可用向量模型，请先在 <Link className='af-link-btn' to='/providers'>模型管理</Link> 添加或启用向量模型。
        </span>}
        <ChunkingFields draft={draft} update={(patch) => setDraft({ ...draft, ...patch })} maxInputTokens={maxInputTokens} />
        {rebuilding ? <span className='af-muted'>正在重建索引，请在重建结束后编辑。</span>
          : willRebuild && <span role='status'>这将重新处理全部 {editing.documentCount} 份文档，可能产生模型费用。成功后切换新索引。</span>}
      </FieldGroup>
      <SwitchField label='启用知识库' checked={draft.enabled} hint='停用后保留绑定，Agent 不再检索此库。'
        onChange={(enabled) => setDraft({ ...draft, enabled })} />
    </FormDialog>
    <ConfirmDialog open={confirm} title='保存修改并重建索引？'
      description={`将重新处理全部 ${editing?.documentCount} 份文档，可能产生模型费用。成功后新设置和索引一起生效。`}
      confirmLabel='确认保存并重建' danger={false} onConfirm={save} onCancel={() => setConfirm(false)} />
  </>
}
