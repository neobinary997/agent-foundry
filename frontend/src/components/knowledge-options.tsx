import { useCallback } from 'react'
import { Link } from 'react-router'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { knowledgeModeLabels, type KnowledgeMode } from '../api/agents'
import { listChannels } from '../api/channels'
import { listKnowledgeBases } from '../api/knowledge'
import { useCollection } from '../hooks/use-collection'
import { FieldGroup } from './saas-ui/form-dialog'
import { Select } from './saas-ui/select'

export type RetrievalDraft = {
  knowledgeTopK: string
  knowledgeMinScore: string
}

export type KnowledgeDraft = RetrievalDraft & {
  knowledgeBaseIds: number[]
  knowledgeMode: KnowledgeMode
  knowledgeMaxChars: string
}

export const retrievalDefaults = { knowledgeTopK: '5', knowledgeMinScore: '0.3' }

export function RetrievalFields({ draft, update }: {
  draft: RetrievalDraft
  update: (changes: Partial<RetrievalDraft>) => void
}) {
  return <div className='su-field-pair'>
    <Label><span>最多召回条数（Top K）</span>
      <Input type='number' min={1} max={20} required value={draft.knowledgeTopK}
        onChange={(e) => update({ knowledgeTopK: e.target.value })} />
    </Label>
    <Label><span>最低相似度（-1 ~ 1）</span>
      <Input type='number' min={-1} max={1} step='any' required value={draft.knowledgeMinScore}
        onChange={(e) => update({ knowledgeMinScore: e.target.value })} />
    </Label>
  </div>
}

export function KnowledgeOptions({ agentId, draft, update, supportTools }: {
  agentId?: number
  draft: KnowledgeDraft
  update: (changes: Partial<KnowledgeDraft>) => void
  supportTools: boolean
}) {
  const bases = useCollection(listKnowledgeBases)
  const channels = useCollection(useCallback(async (signal: AbortSignal) => agentId
    ? (await listChannels('', '', signal)).filter((c) => c.agentId === agentId) : [], [agentId]))
  const ids = draft.knowledgeBaseIds
  const toolMode = draft.knowledgeMode === 'TOOL'

  return <FieldGroup title='绑定知识库' summary={ids.length
    ? `已选 ${ids.length} 个 · ${knowledgeModeLabels[draft.knowledgeMode]} · Top ${draft.knowledgeTopK}` : '未绑定'}>
    {bases.error ? <div className='af-field-error'>
      {bases.error} <Button type='button' variant='outline' onClick={bases.reload}>重试</Button>
    </div> : bases.loading ? <span className='af-muted'>正在加载知识库…</span>
      : !bases.rows.length ? <span className='af-muted'>暂无知识库，可先前往 <Link className='af-link-btn' to='/knowledge-bases'>知识库</Link> 创建。</span>
      : <div className='grid gap-2'>
        {bases.rows.map((base) => {
          const checked = ids.includes(base.id)
          return <Card key={base.id} className='af-binding-card'>
            <div className='af-binding-head'>
              <Label>
                <Checkbox checked={checked} disabled={!base.enabled && !checked}
                  onCheckedChange={(value) => update({ knowledgeBaseIds: value ? [...ids, base.id] : ids.filter((id) => id !== base.id) })} />
                <span>{base.name}</span>
                {!base.enabled && <Badge variant='secondary' className='af-badge af-badge-warning'>已停用</Badge>}
              </Label>
              <span className='af-muted'>{base.documentCount} 份文档</span>
            </div>
          </Card>
        })}
      </div>}
    {!!ids.length && <>
      <Label>
        <span>检索模式</span>
        <Select value={draft.knowledgeMode} aria-label='检索模式'
          onValueChange={(value) => update({ knowledgeMode: value as KnowledgeMode })}
          options={[
            { value: 'AUTO', label: knowledgeModeLabels.AUTO },
            { value: 'TOOL', label: knowledgeModeLabels.TOOL, disabled: !supportTools },
          ]} />
        <small>{toolMode
          ? '模型自行决定是否检索和查询内容，每次任务最多检索 3 次。所有检索共用参考资料总字符上限。'
          : '每次回答前，用用户的原始问题检索一次。'}</small>
        {!supportTools && <small>如需工具检索，请选择支持工具调用的对话模型。</small>}
      </Label>
      <div className='text-sm text-muted-foreground'>
        {channels.error ? <div className='af-field-error'>无法确认关联渠道。<Button type='button' variant='link' onClick={channels.reload}>重试</Button></div>
          : !!channels.rows.length && <div>已关联飞书渠道：{channels.rows.map((c) => c.name).join('、')}</div>}
        使用此 Agent 的飞书私聊和群聊也可获得知识库内容。{toolMode ? '模型生成的查询' : '用户的原始问题'}会发送给向量模型，命中的资料会发送给对话模型。
      </div>
      <RetrievalFields draft={draft} update={update} />
      <Label><span>参考资料总字符上限（100 ~ 50000）</span>
        <Input type='number' required min={100} max={50000} value={draft.knowledgeMaxChars}
          onChange={(e) => update({ knowledgeMaxChars: e.target.value })} />
      </Label>
    </>}
  </FieldGroup>
}
