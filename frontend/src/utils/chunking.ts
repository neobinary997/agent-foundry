import type { ChunkSettings, ChunkStrategy } from '../api/knowledge'

export const strategyOptions = [
  { value: 'RECURSIVE', label: '递归切分', hint: '优先保留段落，继续拆分过长的内容，并合并相邻短段。' },
  { value: 'MARKDOWN', label: 'Markdown 结构切分', hint: '按标题分章，保留章节路径。非 Markdown 文件和无标题内容使用递归切分。' },
  { value: 'FIXED', label: '固定长度切分', hint: '优先在窗口后半段的换行处切分，否则按长度截断。' },
] as const

export type ChunkDraft = {
  chunkStrategy: ChunkStrategy
  chunkConfig: ChunkSettings['chunkConfig']
  chunkSize: string
  chunkOverlap: string
}

function normalize(strategy: ChunkStrategy, config?: ChunkSettings['chunkConfig']): ChunkSettings['chunkConfig'] {
  if (strategy === 'RECURSIVE') return { separatorPreset: config?.separatorPreset ?? 'DEFAULT' }
  if (strategy === 'MARKDOWN') return { headingLevel: config?.headingLevel ?? 6 }
  return {}
}

export function chunkDraft(base?: ChunkSettings): ChunkDraft {
  const chunkStrategy = base ? base.chunkStrategy ?? 'FIXED' : 'RECURSIVE'
  return {
    chunkStrategy, chunkConfig: normalize(chunkStrategy, base?.chunkConfig),
    chunkSize: String(base?.chunkSize ?? 800), chunkOverlap: String(base?.chunkOverlap ?? 100),
  }
}

export function chunkSettings(draft: ChunkDraft, embeddingModelId: number): ChunkSettings {
  const { chunkSize, chunkOverlap, chunkStrategy, chunkConfig } = draft
  return {
    embeddingModelId, chunkSize: Number(chunkSize), chunkOverlap: Number(chunkOverlap),
    chunkStrategy, chunkConfig: normalize(chunkStrategy, chunkConfig),
  }
}

export function changedSettings(base: ChunkSettings, next: ChunkSettings) {
  const current = chunkSettings(chunkDraft(base), base.embeddingModelId)
  return current.embeddingModelId !== next.embeddingModelId || current.chunkStrategy !== next.chunkStrategy
    || current.chunkOverlap !== next.chunkOverlap || current.chunkSize !== next.chunkSize
    || current.chunkConfig.headingLevel !== next.chunkConfig.headingLevel
    || current.chunkConfig.separatorPreset !== next.chunkConfig.separatorPreset
}

export function validateChunks(draft: ChunkDraft, maxInputTokens?: number | null) {
  const size = Number(draft.chunkSize)
  const overlap = Number(draft.chunkOverlap)
  if (!Number.isInteger(size) || size < 100 || size > 5000) return '分片长度应为 100 至 5000 的整数'
  if (!draft.chunkOverlap.trim() || !Number.isInteger(overlap) || overlap < 0) return '重叠长度应为非负整数'
  const limit = Math.min(size, maxInputTokens ?? size)
  if (overlap >= limit) return `重叠长度必须小于有效分片长度（${limit} 字符）`
  return ''
}

export function chunkSummary(base: ChunkSettings) {
  const { chunkStrategy, chunkConfig } = chunkDraft(base)
  const strategy = strategyOptions.find((item) => item.value === chunkStrategy)?.label
  const option = chunkStrategy === 'MARKDOWN' ? ` · 最深 H${chunkConfig.headingLevel}`
    : chunkStrategy === 'RECURSIVE' ? (chunkConfig.separatorPreset === 'PARAGRAPH' ? ' · 按段落' : ' · 默认分隔符') : ''
  return `${strategy}${option} · 每片 ${base.chunkSize} 字符，重叠 ${base.chunkOverlap} 字符`
}
