import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from './saas-ui/select'
import { strategyOptions, type ChunkDraft } from '../utils/chunking'

const levels = Array.from({ length: 6 }, (_, i) => ({ value: String(i + 1), label: i ? 'H1 至 H' + (i + 1) : '仅 H1' }))

export function ChunkingFields({ draft, update, maxInputTokens }: {
  draft: ChunkDraft
  update: (change: Partial<ChunkDraft>) => void
  maxInputTokens?: number | null
}) {
  const { chunkStrategy, chunkConfig } = draft
  const strategy = strategyOptions.find((item) => item.value === chunkStrategy)
  return <>
    <div className='su-field-pair'>
      <Label><span>分片策略 *</span>
        <Select aria-label='分片策略' required value={chunkStrategy} options={strategyOptions}
          onValueChange={(value) => {
            const choice = strategyOptions.find((item) => item.value === value)
            if (choice && choice.value !== chunkStrategy) update({ chunkStrategy: choice.value, chunkConfig: {} })
          }} />
      </Label>
      {chunkStrategy === 'RECURSIVE' && <Label><span>分隔符预设</span>
        <Select aria-label='分隔符预设' value={chunkConfig.separatorPreset ?? 'DEFAULT'}
          options={[
            { value: 'DEFAULT', label: '默认 · 段落、标点和空白' },
            { value: 'PARAGRAPH', label: '按段落 · 空行和换行' },
          ]}
          onValueChange={(value) => update({ chunkConfig: { separatorPreset: value === 'PARAGRAPH' ? value : 'DEFAULT' } })} />
      </Label>}
      {chunkStrategy === 'MARKDOWN' && <Label><span>标题层级</span>
        <Select aria-label='标题层级' value={String(chunkConfig.headingLevel ?? 6)} options={levels}
          onValueChange={(value) => update({ chunkConfig: { headingLevel: Number(value) } })} />
      </Label>}
    </div>
    <small className='-mt-2'>{strategy?.hint}</small>
    <div className='su-field-pair'>
      <Label><span>分片长度（字符） *</span>
        <Input required type='number' min={100} max={5000} value={draft.chunkSize}
          onChange={(e) => update({ chunkSize: e.target.value })} />
      </Label>
      <Label><span>相邻分片重叠长度（字符） *</span>
        <Input required type='number' min={0} max={4999} value={draft.chunkOverlap}
          onChange={(e) => update({ chunkOverlap: e.target.value })} />
      </Label>
    </div>
    {maxInputTokens != null && maxInputTokens < Number(draft.chunkSize) && <small className='-mt-2'>
      受向量模型输入上限限制，每片最多取 {maxInputTokens} 字符。
    </small>}
  </>
}
