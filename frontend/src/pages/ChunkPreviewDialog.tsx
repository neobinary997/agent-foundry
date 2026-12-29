import { useCallback, useMemo, useRef, useState } from 'react'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ApiError } from '../api/client'
import {
  listDocuments, previewChunks, saveKnowledgeBase, uploadDocument,
  type ChunkPreview, type KnowledgeBase, type KnowledgeDocument,
} from '../api/knowledge'
import { ChunkingFields } from '../components/chunking-fields'
import { ConfirmDialog } from '../components/saas-ui/confirm-dialog'
import { FieldGroup, FormDialog } from '../components/saas-ui/form-dialog'
import { Pagination } from '../components/saas-ui/list-controls'
import { Select } from '../components/saas-ui/select'
import { useListResult } from '../hooks/use-collection'
import { changedSettings, chunkDraft, chunkSettings, validateChunks } from '../utils/chunking'

type Props = {
  base: KnowledgeBase
  samples?: KnowledgeDocument[]
  onClose: () => void
  reload: () => void
}

function fileProblem(file: File | null) {
  if (!file) return ''
  if (!file.size || file.size > 10 * 1024 * 1024) return '请选择非空且不超过 10 MB 的文件'
  if (!/\.(txt|md|pdf|docx)$/i.test(file.name)) return '仅支持 TXT、Markdown（.md）、PDF 和 DOCX'
  return ''
}

export function ChunkPreviewDialog({ base, samples, onClose, reload }: Props) {
  const [draft, setDraft] = useState(() => chunkDraft(base))
  const [file, setFile] = useState<File | null>(null)
  const [documentId, setDocumentId] = useState(samples?.[0]?.id)
  const [page, setPage] = useState(1)
  const [confirm, setConfirm] = useState<KnowledgeBase | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [stale, setStale] = useState(false)
  const source = samples ? documentId : file
  const config = useMemo(() => chunkSettings(draft, base.embeddingModelId), [draft, base.embeddingModelId])
  const [samplePage, setSamplePage] = useState(1)
  const fromLibrary = samples !== undefined
  const sampleResult = useListResult(useCallback(async (signal: AbortSignal) => {
    if (fromLibrary && samplePage > 1) return listDocuments(base.id, samplePage, signal)
  }, [base.id, samplePage, fromLibrary]))
  const options = samplePage === 1 ? samples : sampleResult.data?.items
  const cache = useRef<{ source: File | number; config: typeof config; revision: string; id: string } | null>(null)
  const changed = changedSettings(base, config)
  const problem = fileProblem(file) || validateChunks(draft, base.embeddingMaxInputTokens)
  const rebuilding = base.pendingModelId != null
  const ready = !problem && !rebuilding && !stale

  // A change to the input invalidates both the displayed page and its upload token immediately.
  const preview = useListResult(useCallback(async (signal) => {
    if (!source || !ready) return
    if (page === 1) await new Promise((resolve) => window.setTimeout(resolve, 350))
    if (signal.aborted) return
    const previous = cache.current
    const id = previous?.source === source && previous.config === config && previous.revision === base.updatedAt
      ? previous.id : undefined
    try {
      const result = await previewChunks(base.id, source, config, page, signal, id)
      if (!signal.aborted && result.previewId) {
        cache.current = { source, config, revision: base.updatedAt, id: result.previewId }
      }
      return result
    } catch (cause) {
      if (!signal.aborted && cause instanceof ApiError && cause.status === 409 && id) cache.current = null
      throw cause
    }
  }, [base.id, base.updatedAt, base.documentCount, source, config, ready, page]))
  const result = preview.loading || preview.error ? undefined : preview.data
  const disabled = !result || !ready || (!changed && (!file || !result.previewToken))
  const saveLabel = rebuilding ? '正在重建…' : changed ? '应用到知识库' : samples ? '' : '确认上传并处理'

  function resetPage() {
    setPage(1)
    setStale(false)
    setError('')
  }

  async function save() {
    if (confirm && (confirm.updatedAt !== base.updatedAt || confirm.documentCount !== base.documentCount)) {
      setConfirm(null)
      setStale(true)
      return setError('知识库已更新，请核对最新设置后重新预览。')
    }
    if (disabled || saving) return
    if (changed && base.documentCount && !confirm) return setConfirm(base)
    setConfirm(null)
    setError('')
    setSaving(true)
    try {
      if (changed) {
        await saveKnowledgeBase(base, {
          name: base.name, description: base.description, enabled: base.enabled, ...config,
        })
        if (samples) onClose()
        else {
          resetPage()
          preview.reload()
        }
      } else if (file && result.previewToken) {
        await uploadDocument(base.id, file, result.previewToken)
        onClose()
      }
      reload()
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 409) {
        setStale(true)
        reload()
      }
      setError(cause instanceof Error ? cause.message : '操作失败，请重试')
    } finally {
      setSaving(false)
    }
  }

  return <>
    <FormDialog open size='large' title={(samples ? '分片预览' : '上传文档') + ' · ' + base.name}
      description='调整参数后自动预览。预览不保存文件或分片，也不调用模型。'
      dirty={!!file || changed} saving={saving} error={error} saveDisabled={disabled}
      labels={{ cancel: samples ? '关闭' : '取消', save: saveLabel, saving: changed ? '正在应用…' : '上传中…' }}
      onClose={onClose} onSave={() => void save()}>
      <FieldGroup title={samples ? '库内文档' : '手动上传'}>
        {samples ? <Label><span>样例文档</span>
          <Select aria-label='样例文档' value={String(documentId)} placeholder='请选择已有文档'
            options={(options ?? []).map((doc) => ({ value: String(doc.id), label: doc.name + ' · #' + doc.id }))}
            onValueChange={(value) => { resetPage(); setDocumentId(Number(value)) }} />
          {base.documentCount > 20 && <Pagination page={samplePage} total={base.documentCount}
            pages={Math.ceil(base.documentCount / 20)} disabled={sampleResult.loading}
            onPageChange={(number) => { resetPage(); setDocumentId(undefined); setSamplePage(number) }} />}
          {sampleResult.error && <Button type='button' variant='outline' onClick={sampleResult.reload}>重试加载样例</Button>}
        </Label> : <Label><span>选择文件 *</span>
          <Input required type='file' accept='.txt,.md,.pdf,.docx'
            onChange={(event) => { resetPage(); setFile(event.target.files?.[0] ?? null) }} />
          <small>支持 TXT、Markdown、含文本的 PDF 和 DOCX，最大 10 MB。确认上传后原件保存在本地磁盘，正文将发送给「{base.embeddingModelName}」。</small>
        </Label>}
        <ChunkingFields draft={draft} maxInputTokens={base.embeddingMaxInputTokens}
          update={(patch) => { resetPage(); setDraft({ ...draft, ...patch }) }} />
        {problem && <span className='af-field-error' role='alert'>{problem}</span>}
        {rebuilding ? <Alert>正在重建索引，请等待设置生效后再确认上传。</Alert> : changed && <div className='flex flex-wrap items-center justify-between gap-2'>
          <span className='af-muted'>参数仅用于试切。应用后将更新整个知识库{base.documentCount ? '并重建现有文档索引' : ''}。</span>
          <Button type='button' variant='outline' onClick={() => { resetPage(); setDraft(chunkDraft(base)) }}>恢复生效设置</Button>
        </div>}
        {base.lastError && <Alert variant='destructive'>重建失败，已保留旧设置。{base.lastError}</Alert>}
        {stale && <Button type='button' variant='outline' onClick={() => { setDraft(chunkDraft(base)); resetPage() }}>
          使用生效设置重新预览
        </Button>}
      </FieldGroup>
      {source && ready && <FieldGroup title='分片预览'>
        {preview.loading && <span className='af-muted' role='status'>正在生成预览…</span>}
        {preview.error && <div className='flex items-center gap-3'>
          <span className='af-field-error' role='alert'>{preview.error}</span>
          <Button type='button' variant='outline' onClick={preview.reload}>重试</Button>
        </div>}
        {result && <PreviewResults data={result} onPageChange={setPage} />}
      </FieldGroup>}
    </FormDialog>
    <ConfirmDialog open={!!confirm} title='将试切参数应用到整个知识库？'
      description={`全部 ${confirm?.documentCount ?? base.documentCount} 份文档将重新切分和向量化，可能产生模型费用。成功后新设置生效。${file ? '此次不会上传已选文件。' : ''}`}
      confirmLabel='应用并重建' danger={false} onConfirm={() => void save()} onCancel={() => setConfirm(null)} />
  </>
}

export function PreviewResults({ data, onPageChange }: { data: ChunkPreview; onPageChange: (page: number) => void }) {
  const stats = [
    ['分片总数', data.total], ['最短', data.minLength], ['平均', Number(data.averageLength.toFixed(1))], ['最长', data.maxLength],
  ]
  return <>
    <dl className='grid grid-cols-4 divide-x rounded-lg border py-3 text-center tabular-nums' role='status'>
      {stats.map(([label, value]) => <div key={label}>
        <dt className='text-xs text-muted-foreground'>{label}</dt>
        <dd className='mt-1 text-lg font-semibold'>{value}</dd>
      </div>)}
    </dl>
    <div className='grid gap-1.5 text-xs tabular-nums'>
      <p className='mb-1 text-muted-foreground'>分片长度分布（字符） · 有效上限 {data.effectiveSize}</p>
      {data.distribution.map((bucket) => <div key={bucket.label} className='grid grid-cols-[5rem_1fr_3.5rem] items-center gap-2'>
        <span>{bucket.label}</span>
        <div className='h-1.5 overflow-hidden rounded-full bg-muted' aria-hidden='true'>
          <div className='h-full rounded-full bg-primary' style={{ width: (100 * bucket.count / Math.max(data.total, 1)) + '%' }} />
        </div>
        <span className='text-right'>{bucket.count} 片</span>
      </div>)}
    </div>
    {data.total > data.pageSize && <Pagination disabled={false} page={data.page} total={data.total} pages={Math.ceil(data.total / data.pageSize)}
      onPageChange={onPageChange} />}
    {data.items.map((chunk) => <Card key={chunk.chunkIndex} className='af-binding-card'>
      <div className='flex flex-wrap items-center justify-between gap-2'>
        <strong className='wrap-anywhere'>第 {chunk.chunkIndex + 1} 片{chunk.location && ' · ' + chunk.location}</strong>
        <span className='af-muted text-xs'>{chunk.charCount} 字符</span>
      </div>
      <div className='whitespace-pre-wrap wrap-anywhere'>{chunk.content}</div>
    </Card>)}
  </>
}
