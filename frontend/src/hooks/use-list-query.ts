import { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router'

type FilterKey = 'protocol' | 'providerId' | 'transportType' | 'enabled' | 'role'

export const PAGE_SIZES = [10, 20, 50, 100]

export function useListQuery(extra?: Exclude<FilterKey, 'enabled'>) {
  const [params, setParams] = useSearchParams()
  const keyword = params.get('keyword') ?? ''
  const [search, setSearch] = useState(keyword)
  const [composing, setComposing] = useState(false)
  const enabled = params.get('enabled') ?? ''
  const protocol = params.get('protocol') ?? ''
  const providerId = params.get('providerId') ?? ''
  const transportType = params.get('transportType') ?? ''
  const role = params.get('role')
  const filters = {
    keyword,
    role: extra === 'role' && (role === 'ADMIN' || role === 'SUPER_ADMIN') ? role : '',
    enabled: ['true', 'false'].includes(enabled) ? enabled : '',
    protocol: extra === 'protocol' && ['OPENAI', 'ANTHROPIC'].includes(protocol) ? protocol : '',
    providerId: extra === 'providerId' && /^[1-9]\d*$/.test(providerId)
      && Number.isSafeInteger(Number(providerId)) ? providerId : '',
    transportType: extra === 'transportType' && ['STREAMABLE_HTTP', 'SSE'].includes(transportType)
      ? transportType : '',
  }
  const page = Number(params.get('page'))
  const size = Number(params.get('size'))

  const apply = useCallback((changes: Partial<Record<FilterKey | 'page' | 'size' | 'keyword', string>>) => {
    const next = new URLSearchParams(params)
    if (!changes.page) next.delete('page')
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value)
      else next.delete(key)
    }
    setParams(next, { replace: true })
  }, [params, setParams])

  useEffect(() => setSearch(keyword), [keyword])
  useEffect(() => {
    if (composing || search.trim() === keyword) return
    const timer = window.setTimeout(() => apply({ keyword: search.trim() }), 250)
    return () => window.clearTimeout(timer)
  }, [composing, search, keyword, apply])

  return {
    filters,
    search,
    setSearch,
    setComposing,
    hasFilters: Object.values(filters).some(Boolean),
    setFilter: (key: FilterKey, value: string) => apply({ [key]: value, keyword: search.trim() }),
    clear: () => {
      setSearch('')
      apply({ keyword: '', enabled: '', providerId: '', protocol: '', transportType: '', role: '' })
    },
    page: Number.isSafeInteger(page) && page > 0 ? page : 1,
    pageSize: PAGE_SIZES.includes(size) ? size : 20,
    setPage: (value: number) => apply({ page: value <= 1 ? '' : String(value) }),
    setPageSize: (value: number) => apply({ size: String(value) }),
  }
}

export type ListQuery = ReturnType<typeof useListQuery>
