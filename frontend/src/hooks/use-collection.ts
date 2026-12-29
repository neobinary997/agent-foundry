import { useCallback, useEffect, useState } from 'react'

type Loader<T> = (signal: AbortSignal) => Promise<T>

type Result<T> = {
  source: Loader<T>
  revision: number
  rows?: T
  updatedAt?: number
  error?: string
}

// The loader identity represents the applied filters. Only same-query refreshes retain rows.
export function useListResult<T>(load: Loader<T>) {
  const [revision, setRevision] = useState(0)
  const reload = useCallback(() => setRevision((value) => value + 1), [])
  const [result, setResult] = useState<Result<T>>()
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    load(signal).then(
      (rows) => {
        if (!signal.aborted) setResult({ source: load, revision, rows, updatedAt: Date.now() })
      },
      (error: unknown) => {
        if (signal.aborted) return
        setResult((previous) => ({
          source: load,
          revision,
          updatedAt: previous?.source === load ? previous.updatedAt : undefined,
          rows: previous?.source === load ? previous.rows : undefined,
          error: error instanceof Error ? error.message : '加载数据失败',
        }))
      },
    )
    return () => controller.abort()
  }, [load, revision])

  const current = result?.source === load ? result : undefined
  const loading = current?.revision !== revision
  return {
    data: current?.rows,
    updatedAt: current?.updatedAt,
    loading,
    error: loading ? undefined : current?.error,
    reload,
  }
}

export function useCollection<T>(load: Loader<T[]>) {
  const { data, ...state } = useListResult(load)
  return { rows: data ?? [], ...state }
}

export type Collection<T> = ReturnType<typeof useCollection<T>>
