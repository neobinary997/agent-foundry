import { useEffect, useRef, useState } from 'react'
import { Search } from 'lucide-react'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { RetrievalFields, retrievalDefaults } from '../components/knowledge-options'
import { searchKnowledge, type KnowledgeBase, type SearchResult } from '../api/knowledge'

export function KnowledgeSearch({ base }: { base: KnowledgeBase }) {
  const [query, setQuery] = useState('')
  const [draft, setDraft] = useState(retrievalDefaults)
  const [result, setResult] = useState<SearchResult | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])

  async function search() {
    if (active.current || !query.trim()) return
    const controller = new AbortController()
    active.current = controller
    setBusy(true)
    setResult(null)
    setError('')
    try {
      const data = await searchKnowledge(base.id, {
        query: query.trim(), topK: Number(draft.knowledgeTopK), minScore: Number(draft.knowledgeMinScore),
      }, controller.signal)
      if (!controller.signal.aborted) setResult(data)
    } catch (cause) {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : '检索失败')
    } finally {
      active.current = null
      setBusy(false)
    }
  }

  return <div className='grid items-start gap-5 @3xl:grid-cols-[minmax(18rem,2fr)_minmax(0,3fr)]'>
    <Card className='px-4'>
      <form onSubmit={(event) => { event.preventDefault(); void search() }}>
        <fieldset className='su-group-fields' disabled={busy}>
          <Label><span>检索问题</span>
            <Textarea rows={5} maxLength={4000} required value={query} placeholder='输入一个与知识库内容相关的问题'
              onChange={(event) => { setQuery(event.target.value); setResult(null); setError('') }} />
            <small>问题会发送给「{base.embeddingModelName}」，测试不会生成对话或运行记录。</small>
          </Label>
          <RetrievalFields draft={draft} update={(changes) => { setDraft({ ...draft, ...changes }); setResult(null); setError('') }} />
          <Button type='submit' disabled={!query.trim() || !base.enabled || !base.documentCount}>
            <Search size={15} />{busy ? '正在检索…' : '测试检索'}
          </Button>
          {(!base.enabled || !base.documentCount) && <small>{base.enabled ? '请先上传文档。' : '请先启用知识库。'}</small>}
        </fieldset>
      </form>
    </Card>
    <div className='grid min-w-0 gap-3'>
      {error && <Alert variant='destructive'>{error}</Alert>}
      {result ? <>
        <div role='status' className='af-muted tabular-nums'>命中 {result.hits.length} 个分片 · 耗时 {result.durationMs} ms</div>
        {!result.hits.length ? (
          <div className='af-well'>
            <div className='af-muted rounded-(--radius-control) border border-dashed border-border bg-card p-6 text-center'>
              没有匹配的分片，尝试更换问题或降低最低相似度。
            </div>
          </div>
        ) : (
          <div className='af-well'>
            {result.hits.map((hit) => {
              const pct = Math.max(4, Math.min(100, Math.round(Math.max(0, hit.score) * 100)))
              return (
                <div key={hit.chunkId} className='af-well-item flex flex-col gap-2 px-4 py-3.5'>
                  <div className='flex flex-wrap items-center justify-between gap-2'>
                    <strong className='text-sm font-semibold wrap-anywhere'>{hit.documentName}</strong>
                    <div className='flex items-center gap-2'>
                      <div className='hidden h-1.5 w-16 overflow-hidden rounded-full bg-muted sm:block' aria-hidden='true'>
                        <div className='h-full rounded-full bg-(--tone-blue)' style={{ width: `${pct}%` }} />
                      </div>
                      <Badge variant='secondary' className='af-badge af-badge-info af-mono'>
                        相似度 {hit.score.toFixed(4)}
                      </Badge>
                    </div>
                  </div>
                  <span className='af-mono af-muted text-xs'>
                    第 {hit.chunkIndex + 1} 片 · #{hit.chunkId}
                    {hit.location && ' · ' + hit.location}
                  </span>
                  <div className='whitespace-pre-wrap text-[0.84375rem] leading-relaxed wrap-anywhere'>{hit.content}</div>
                </div>
              )
            })}
          </div>
        )}
      </> : !error && <div className='af-well'>
        <div className='af-muted rounded-(--radius-control) border border-dashed border-border bg-card p-8 text-center'>
          {busy ? '正在查找相关分片…' : '检索后可查看分片原文、出处和相似度。'}
        </div>
      </div>}
    </div>
  </div>
}
