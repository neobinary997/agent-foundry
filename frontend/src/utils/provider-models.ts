import type { ModelView } from '../api/models'
import type { ProviderView } from '../api/providers'
import type { ListQuery } from '../hooks/use-list-query'

export function legacyModelPath(search: string) {
  const params = new URLSearchParams(search)
  const enabled = params.get('enabled')
  if (enabled) params.set('modelEnabled', enabled)
  params.delete('enabled')
  params.delete('page')
  return '/providers' + (params.size ? '?' + params : '')
}

export function groupProviderModels(providers: ProviderView[], models: ModelView[], filters: ListQuery['filters']) {
  const { providerId, enabled, protocol, modelEnabled, modelType } = filters
  const keyword = filters.keyword.trim().toLowerCase()
  const matches = (text: string | null) => text?.toLowerCase().includes(keyword)
  const grouped = new Map<number, ModelView[]>()
  for (const model of models) {
    const group = grouped.get(model.providerId) ?? []
    group.push(model)
    grouped.set(model.providerId, group)
  }

  return providers.flatMap((provider) => {
    if ((providerId && String(provider.id) !== providerId) || (enabled && String(provider.enabled) !== enabled)
      || (protocol && provider.protocol !== protocol)) return []

    const matchProvider = !keyword || [provider.name, provider.baseUrl, provider.remark].some(matches)
    const children = (grouped.get(provider.id) ?? []).filter((model) =>
      (!modelEnabled || String(model.enabled) === modelEnabled)
      && (!modelType || model.modelType === modelType)
      && (matchProvider || matches(model.modelCode) || matches(model.displayName)))
    if ((!matchProvider || modelEnabled || modelType) && !children.length) return []
    return [{ ...provider, children, expand: !!providerId || !!modelEnabled || !!modelType || (!!keyword && children.length > 0) }]
  })
}
