import { useCallback, useState } from 'react'
import { FileText, Upload } from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Empty, EmptyTitle } from '@/components/ui/empty'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ConfirmDialog } from '../components/saas-ui/confirm-dialog'
import { DialogFrame, FieldGroup, FormDialog } from '../components/saas-ui/form-dialog'
import { Pagination } from '../components/saas-ui/list-controls'
import { useListResult } from '../hooks/use-collection'
import {
  deleteDocument, listChunks, retryDocument, uploadDocument, type KnowledgeBase, type KnowledgeDocument,
} from '../api/knowledge'

type Props = { base: KnowledgeBase; docs: KnowledgeDocument[]; reload: () => void }

export function KnowledgeDocuments({ base, docs, reload }: Props) {
  const [upload, setUpload] = useState(false)
  const [preview, setPreview] = useState<KnowledgeDocument | null>(null)
  const [remove, setRemove] = useState<KnowledgeDocument | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const disabled = !!base.pendingModelId || busy

  async function mutate(doc: KnowledgeDocument, deleting: boolean) {
    if (disabled) return
    setBusy(true)
    setError('')
    try {
      if (deleting) await deleteDocument(base.id, doc.id)
      else await retryDocument(base.id, doc.id)
      reload()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '操作失败')
    } finally {
      setBusy(false)
      setRemove(null)
    }
  }

  return <>
    <div className='flex flex-wrap items-center justify-between gap-2'>
      <span className='af-muted'>{docs.length} 份文档 · {base.embeddingModelName}</span>
      <Button type='button' disabled={disabled} onClick={() => { setError(''); setUpload(true) }}>
        <Upload size={15} />上传文档
      </Button>
    </div>
    {error && <Alert variant='destructive'>{error}</Alert>}
    {!docs.length ? <Empty className='af-empty'>
      <FileText size={25} /><EmptyTitle>暂无文档</EmptyTitle>
      <span>支持 TXT、Markdown、PDF 和 DOCX，每份不超过 10 MB。</span>
    </Empty> : <ul className='divide-y border-y'>
      {docs.map((doc) => {
        const processing = doc.status === 'PENDING' || doc.status === 'PROCESSING'
        const failed = doc.status === 'FAILED'
        return <li key={doc.id} className='flex flex-wrap items-center gap-x-5 gap-y-2 py-3'>
          <div className='min-w-0 flex-[1_1_16rem]'>
            <div className='flex flex-wrap items-center gap-2'>
              <strong className='font-medium'>{doc.name}</strong>
              <Badge variant='secondary' className={'af-badge ' + (failed ? 'af-badge-danger' : processing ? 'af-badge-warning' : 'af-badge-success')}>
                {failed ? '处理失败' : doc.status === 'PENDING' ? '排队中' : processing ? `处理中 ${doc.progress}%` : '已就绪'}
              </Badge>
            </div>
            <div className='af-muted mt-1 text-xs'>
              文档 #{doc.id} · {Math.ceil(doc.sizeBytes / 1024).toLocaleString()} KB · {doc.chunkCount} 个分片
            </div>
            {doc.lastError && <div className='af-field-error'>{doc.lastError}</div>}
          </div>
          <div className='flex flex-wrap items-center gap-1'>
            <Button type='button' variant='link' className='af-link-btn' disabled={!doc.chunkCount}
              onClick={() => setPreview(doc)}>查看分片</Button>
            <Button type='button' variant='ghost' disabled={disabled || processing}
              onClick={() => void mutate(doc, false)}>{failed ? '重试' : '重新处理'}</Button>
            <Button type='button' variant='ghost' disabled={disabled}
              onClick={() => setRemove(doc)}>删除</Button>
          </div>
        </li>
      })}
    </ul>}
    {upload && <UploadDialog base={base} onClose={() => setUpload(false)} reload={reload} />}
    {preview && <ChunkPreview baseId={base.id} doc={preview} onClose={() => setPreview(null)} />}
    <ConfirmDialog open={!!remove} title={`删除文档「${remove?.name}」？`}
      description='文档将停止参与检索，原件、分片和向量将被清理。此操作不可恢复。'
      confirmLabel='确认删除' busy={busy} onConfirm={() => { if (remove) void mutate(remove, true) }} onCancel={() => setRemove(null)} />
  </>
}

function UploadDialog({ base, onClose, reload }: { base: KnowledgeBase; onClose: () => void; reload: () => void }) {
  const [file, setFile] = useState<File | null>(null)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  async function save() {
    if (!file) return
    if (!file.size || file.size > 10 * 1024 * 1024) return setError('请选择非空且不超过 10 MB 的文件')
    if (!/\.(txt|md|pdf|docx)$/i.test(file.name)) return setError('仅支持 TXT、Markdown（.md）、PDF 和 DOCX')
    setSaving(true)
    setError('')
    try {
      await uploadDocument(base.id, file)
      onClose()
      reload()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '上传文档失败')
    } finally {
      setSaving(false)
    }
  }

  return <FormDialog open title={'上传文档 · ' + base.name} saving={saving} saveDisabled={!file || !!base.pendingModelId}
    dirty={!!file} error={error} onClose={onClose} onSave={() => void save()}
    labels={{ cancel: '取消', save: '上传并处理', saving: '上传中…' }}>
    <FieldGroup title='手动上传'>
      <Label><span>选择文件 *</span>
        <Input required type='file' accept='.txt,.md,.pdf,.docx'
          onChange={(e) => { setFile(e.target.files?.[0] ?? null); setError('') }} />
        <small>支持 TXT、Markdown、含文本的 PDF 和 DOCX，最大 10 MB。</small>
      </Label>
      <div className='af-muted'>原件保存在服务器本地磁盘，文档内容会发送给向量模型「{base.embeddingModelName}」处理。</div>
    </FieldGroup>
  </FormDialog>
}

function ChunkPreview({ baseId, doc, onClose }: { baseId: number; doc: KnowledgeDocument; onClose: () => void }) {
  const [page, setPage] = useState(1)
  const { data, error, loading, reload } = useListResult(useCallback(
    (signal) => listChunks(baseId, doc.id, page, signal), [baseId, doc.id, page],
  ))
  return <DialogFrame open size='large' title={'分片预览 · ' + doc.name}
    description={`文档 #${doc.id} · 当前生效版本`} saving={false} saveDisabled error={error}
    labels={{ cancel: '关闭', save: '', saving: '' }} onSave={onClose} onClose={onClose}>
    {loading && <div role='status'>正在加载…</div>}
    {error && <Button type='button' variant='outline' onClick={reload}>重试</Button>}
    {data && <>
      <Pagination page={page} total={data.total} pages={Math.max(1, Math.ceil(data.total / data.pageSize))}
        disabled={loading} onPageChange={setPage} />
      <div className='mt-3 grid gap-3'>
        {!data.items.length && <span className='af-muted'>此版本暂无分片</span>}
        {data.items.map((chunk) => <Card key={chunk.id} className='af-binding-card'>
          <strong>第 {chunk.chunkIndex + 1} 片 · #{chunk.id}{chunk.location && ' · ' + chunk.location}</strong>
          <div className='whitespace-pre-wrap wrap-anywhere'>{chunk.content}</div>
        </Card>)}
      </div>
    </>}
  </DialogFrame>
}
