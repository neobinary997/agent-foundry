import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { ArrowLeft, BookOpen, RefreshCw } from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { EnabledBadge, Identity, ManagementList } from '../components/management-list'
import { ConfirmDialog } from '../components/saas-ui/confirm-dialog'
import { Pagination } from '../components/saas-ui/list-controls'
import { SectionPage } from '../components/saas-ui/section-page'
import { useCollection, useListResult } from '../hooks/use-collection'
import { useListQuery } from '../hooks/use-list-query'
import {
  deleteKnowledgeBase, getKnowledgeBase, listDocuments, listKnowledgeBases,
  rebuildKnowledgeBase, setKnowledgeEnabled, watchDocuments,
  type KnowledgeBase, type KnowledgeDocument, type KnowledgeProgress,
} from '../api/knowledge'
import { KnowledgeBaseDialog, useBaseEditor } from './KnowledgeBaseDialog'
import { KnowledgeDocuments } from './KnowledgeDocuments'
import { ChunkPreviewDialog } from './ChunkPreviewDialog'
import { chunkSummary } from '../utils/chunking'
import { KnowledgeSearch } from './KnowledgeSearch'

export function KnowledgeBasesPage() {
  const [params] = useSearchParams()
  const id = Number(params.get('id'))
  return Number.isSafeInteger(id) && id > 0
    ? <KnowledgeDetail key={id + ':' + params.get('tab')} id={id} tab={params.get('tab')} />
    : <KnowledgeList />
}

function RebuildStatus({ base }: { base: KnowledgeBase }) {
  const failed = base.status === 'FAILED'
  if (!failed && !base.pendingModelId) return null
  return <Badge variant='secondary' className={'af-badge ' + (failed ? 'af-badge-danger' : 'af-badge-warning')}>
    {failed ? '重建失败' : '重建中'}
  </Badge>
}

function KnowledgeList() {
  const navigate = useNavigate()
  const query = useListQuery()
  const { keyword, enabled } = query.filters
  const data = useCollection(useCallback((signal) => listKnowledgeBases(signal, keyword, enabled), [keyword, enabled]))
  const editor = useBaseEditor(data.reload)

  return <>
    <ManagementList
      title='知识库'
      subtitle='上传业务文档、调试切分与向量检索，并绑定至 Agent 作为外部知识源。'
      noun='知识库'
      name={(base) => base.name}
      data={data}
      query={query}
      searchLabel='搜索知识库名称' emptyHint='新建知识库并上传文档，测试检索效果后绑定到 Agent。'
      create={() => editor.create()} edit={editor.edit} toggle={setKnowledgeEnabled} remove={deleteKnowledgeBase}
      deleteHint={(base) => {
        const count = base.agentNames.length
        const impact = count ? `将自动解除与 ${count} 个 Agent 的绑定。` : '当前没有 Agent 绑定该知识库。'
        return impact + '删除将清除文档原件、分片和向量，此操作不可恢复。'
      }}
      extraAction={(base) => <Button type='button' variant='link' className='af-link-btn'
        onClick={() => navigate('?id=' + base.id)}>打开</Button>}
      notice={editor.notice} setNotice={editor.setNotice}
      columns={[
        { id: 'name', label: '名称', mobile: 'title', cell: (base) => <Identity tone='blue' icon={<BookOpen className='size-4' />} name={base.name} detail={base.description} /> },
        { id: 'model', label: '向量模型', width: '21%', cell: (base) => <div className='af-truncate'>{base.embeddingModelName}</div> },
        { id: 'docs', label: '文档', width: '17%', cell: (base) => <div className='flex flex-wrap items-center gap-2 tabular-nums'>
          {base.documentCount} 份 <RebuildStatus base={base} />
        </div> },
        { id: 'agents', label: 'Agent', width: '10%', cell: (base) => <span className='tabular-nums'>{base.agentNames.length}</span> },
      ]} />
    {editor.dialog.open && <KnowledgeBaseDialog editor={editor} />}
  </>
}

const tabs = [
  { key: 'documents', name: '文档管理' },
  { key: 'search', name: '检索测试' },
  { key: 'settings', name: '知识库设置' },
]

function useDocumentProgress(base: KnowledgeBase | undefined, docs: KnowledgeDocument[] | undefined,
                             loading: boolean, reload: () => void) {
  const [progress, setProgress] = useState<KnowledgeProgress>()
  const [error, setError] = useState('')
  useEffect(() => {
    setProgress(undefined)
    setError('')
    if (!base || !docs || loading) return
    const ids = docs.filter((doc) => doc.status === 'PENDING' || doc.status === 'PROCESSING').map((doc) => doc.jobId)
    const busy = ids.length > 0 || !!base.pendingModelId
    let timer = 0
    let controller: AbortController | undefined
    let polls = 0
    const schedule = () => {
      if (document.hidden) return
      timer = window.setTimeout(poll, busy ? 3000 : 30000)
    }
    async function poll() {
      if (document.hidden) return
      if (!busy || ++polls >= 10) return reload()
      controller = new AbortController()
      const { signal } = controller
      try {
        const next = await watchDocuments(base!.id, ids, signal)
        if (signal.aborted) return
        if (next.state.updatedAt !== base!.updatedAt || next.state.pendingModelId !== base!.pendingModelId
            || !next.state.busy || ids.some((id) => !next.tasks.some((task) =>
              task.id === id && (task.status === 'PENDING' || task.status === 'PROCESSING')))) {
          return reload()
        }
        setError('')
        setProgress(next)
      } catch (cause) {
        if (signal.aborted) return
        setError(cause instanceof Error ? cause.message : '获取索引进度失败')
      }
      schedule()
    }
    const visibility = () => {
      window.clearTimeout(timer)
      controller?.abort()
      if (!document.hidden) reload()
    }
    document.addEventListener('visibilitychange', visibility)
    schedule()
    return () => {
      document.removeEventListener('visibilitychange', visibility)
      window.clearTimeout(timer)
      controller?.abort()
    }
  }, [base, docs, loading, reload])
  const rebuild = progress?.tasks.find((task) => task.documentId == null)
  const rows = docs?.map((doc) => {
    const task = progress?.tasks.find((item) => item.id === doc.jobId && item.documentId === doc.id)
    return task ? { ...doc, status: task.status, progress: task.progress, lastError: task.lastError } : doc
  })
  return { rows, rebuild, error }
}

function KnowledgeDetail({ id, tab }: { id: number; tab: string | null }) {
  const active = tabs.find((item) => item.key === tab) ?? tabs[0]
  const showDocuments = active.key === 'documents'
  const loadDocs = active.key !== 'search'
  const [page, setPage] = useState(1)
  const { data, error, loading, reload } = useListResult(useCallback(async (signal: AbortSignal) => {
    const [base, docs] = await Promise.all([getKnowledgeBase(id, signal), loadDocs ? listDocuments(id, page, signal) : null])
    return { base, docs }
  }, [id, loadDocs, page]))
  const base = data?.base
  const progress = useDocumentProgress(base, data?.docs?.items, loading, reload)
  useEffect(() => {
    if (!data?.docs) return
    const last = Math.max(1, Math.ceil(data.docs.total / data.docs.pageSize))
    if (page > last) setPage(last)
  }, [data, page])

  return <SectionPage title={base?.name ?? '知识库'}
    breadcrumb={<Link className='af-link-btn inline-flex items-center gap-1' to='/knowledge-bases'>
      <ArrowLeft size={14} />返回知识库
    </Link>}
    status={base && <><EnabledBadge enabled={base.enabled} /><RebuildStatus base={base} /></>}
    actions={<Button type='button' variant='outline' disabled={loading} onClick={reload}>
      <RefreshCw size={14} />刷新
    </Button>}>
    <div className='grid gap-4 pb-6'>
      <div className='flex items-center'>
        <nav aria-label='知识库详情' className='af-pill-tabs'>
          {tabs.map((item) => (
            <Link
              key={item.key}
              to={'?id=' + id + '&tab=' + item.key}
              aria-current={item === active ? 'page' : undefined}
              className='af-pill-tab no-underline'
            >
              {item.name}
            </Link>
          ))}
        </nav>
      </div>
      {error && <Alert variant='destructive'>{error}</Alert>}
      {loading && !data && <span role='status' className='af-muted'>正在加载…</span>}
      {base?.lastError && <Alert variant='destructive'>{base.lastError}</Alert>}
      {progress.error && <Alert variant='destructive'>{progress.error}</Alert>}
      {base?.pendingModelId && <Alert>正在重建索引{progress.rebuild ? ` · ${progress.rebuild.progress}%` : ''}。新索引就绪前仍使用现有版本。</Alert>}
      {data && (showDocuments
        ? <>
          <KnowledgeDocuments base={data.base} docs={progress.rows ?? []} reload={reload} />
          {data.docs && data.docs.total > data.docs.pageSize && <Pagination page={page} total={data.docs.total}
            pages={Math.ceil(data.docs.total / data.docs.pageSize)} disabled={loading} onPageChange={setPage} />}
        </>
        : active.key === 'search'
          ? <KnowledgeSearch base={data.base} />
          : <KnowledgeSettings base={data.base} samples={progress.rows ?? []} reload={reload} />)}
    </div>
  </SectionPage>
}

function KnowledgeSettings({ base, samples, reload }: { base: KnowledgeBase; samples: KnowledgeDocument[]; reload: () => void }) {
  const [preview, setPreview] = useState(false)
  const editor = useBaseEditor(reload)
  const [confirm, setConfirm] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  async function rebuild() {
    setSaving(true)
    setError('')
    editor.setNotice('')
    try {
      await rebuildKnowledgeBase(base.id)
      editor.setNotice('已提交整库重建')
      reload()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '提交重建失败')
    } finally {
      setSaving(false)
      setConfirm(false)
    }
  }

  return <Card className='max-w-3xl px-4'>
    <div className='flex flex-wrap items-center justify-between gap-2'>
      <strong>基本信息与索引</strong>
      <Button type='button' variant='outline' disabled={!!base.pendingModelId}
        onClick={() => { setError(''); editor.edit(base) }}>编辑设置</Button>
    </div>
    <dl className='grid grid-cols-[auto_1fr] gap-x-6 gap-y-3 [&>dt]:text-muted-foreground'>
      <dt>描述</dt><dd>{base.description || '暂无描述'}</dd>
      <dt>向量模型</dt><dd>{base.embeddingModelName ?? '#' + base.embeddingModelId}</dd>
      <dt>文档来源</dt><dd>手动上传 · 本地磁盘</dd>
      <dt>文档数量</dt><dd>{base.documentCount}</dd>
      <dt>分片策略</dt><dd className='flex flex-wrap items-center gap-2'>
        {chunkSummary(base)}
        <Button type='button' variant='link' className='af-link-btn' disabled={!samples.length || !!base.pendingModelId || saving}
          onClick={() => setPreview(true)}>分片预览</Button>
      </dd>
      <dt>绑定 Agent</dt><dd>{base.agentNames.join('、') || '未绑定'}</dd>
    </dl>
    <div className='flex flex-wrap items-center justify-between gap-3 border-t pt-4'>
      <span className='af-muted'>从保存的原件重新生成分片和向量。</span>
      <Button type='button' variant='outline' onClick={() => setConfirm(true)}
        disabled={!base.documentCount || base.status === 'PROCESSING' || !!base.pendingModelId || saving}>重建索引</Button>
    </div>
    {preview && <ChunkPreviewDialog base={base} samples={samples} reload={reload} onClose={() => setPreview(false)} />}
    {error && <Alert variant='destructive'>{error}</Alert>}
    {editor.notice && <span role='status'>{editor.notice}</span>}
    <ConfirmDialog open={confirm} title='重建全部文档索引？'
      description={`将使用当前向量模型重新处理 ${base.documentCount} 份文档，可能产生模型费用。成功后切换新索引。`}
      confirmLabel='开始重建' danger={false} busy={saving} onConfirm={() => void rebuild()} onCancel={() => setConfirm(false)} />
    {editor.dialog.open && <KnowledgeBaseDialog editor={editor} />}
  </Card>
}
