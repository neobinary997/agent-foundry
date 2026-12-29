import type { ModelView } from '../api/models'

export function canLowerReasoning(model?: Pick<ModelView, 'providerProtocol' | 'supportReasoning'>) {
  return model?.providerProtocol === 'OPENAI' && model.supportReasoning
}

export function runtimeOptions(raw?: string | null): Record<string, unknown> | null {
  if (!raw?.trim()) return {}
  try {
    const value = JSON.parse(raw)
    if (value && typeof value === 'object' && !Array.isArray(value)) return value
  } catch {
    // Preserve invalid stored settings until they can be corrected.
  }
  return null
}

export function withReasoningEffort(options: Record<string, unknown>, low: boolean): string | null {
  const next = { ...options }
  if (low) next.reasoningEffort = 'low'
  else delete next.reasoningEffort
  return Object.keys(next).length ? JSON.stringify(next) : null
}
