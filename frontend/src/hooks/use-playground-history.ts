import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { listPlaygroundMessages } from '../api/playground'
import { appendLiveTurn, EMPTY_HISTORY, mergeHistory, visibleTurns, type ConversationTurn } from '../utils/playground-messages'

type Direction = 'initial' | 'older' | 'newer'

export function usePlaygroundHistory() {
  const [history, setHistory] = useState(EMPTY_HISTORY)
  const [loading, setLoading] = useState<Direction | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [retryDirection, setRetryDirection] = useState<Direction>('initial')
  const request = useRef<AbortController | null>(null)
  const current = useRef(EMPTY_HISTORY)

  const abort = useCallback(() => {
    request.current?.abort()
    request.current = null
  }, [])
  useEffect(() => abort, [abort])

  const update = useCallback((next: typeof EMPTY_HISTORY) => {
    current.current = next
    setHistory(next)
  }, [])

  const reset = useCallback(() => {
    abort()
    update(EMPTY_HISTORY)
    setLoading(null)
    setError(null)
  }, [abort, update])

  const load = useCallback(async (key: string, direction: Direction) => {
    abort()
    const controller = new AbortController()
    request.current = controller
    const { signal } = controller
    setLoading(direction)
    setRetryDirection(direction)
    setError(null)
    try {
      const next = direction
      while (!signal.aborted) {
        const beforeId = next === 'older' ? current.current.rows[0]?.id : undefined
        const afterId = next === 'newer' ? current.current.rows.at(-1)?.id : undefined
        const page = await listPlaygroundMessages(key, { beforeId, afterId }, signal)
        if (signal.aborted) return
        const merged = mergeHistory(current.current, page, beforeId || afterId ? next : 'initial')
        update(merged)
        if (next === 'newer' && merged.pending.some(turn => !turn.error) && !page.hasMore) {
          setError('部分回答尚未同步，已保留本地内容')
        }
        if (next !== 'newer' || page.reset || !page.hasMore || !afterId) break
        if ((merged.rows.at(-1)?.id ?? 0) <= afterId) throw new Error('历史消息未更新，请重试')
      }
    } catch (err) {
      if (!signal.aborted) setError(err instanceof Error ? err.message : '加载消息历史失败')
    } finally {
      if (!signal.aborted) {
        request.current = null
        setLoading(null)
      }
    }
  }, [abort, update])

  const open = useCallback((key: string) => {
    reset()
    if (key) void load(key, 'initial')
  }, [load, reset])

  const complete = useCallback((key: string, turn: ConversationTurn & { runId: number }) => {
    update(appendLiveTurn(current.current, turn))
    void load(key, 'newer')
  }, [load, update])

  const suspend = useCallback(() => {
    abort()
    setLoading(null)
  }, [abort])

  const turns = useMemo(() => visibleTurns(history), [history])
  return { turns, hasOlder: history.hasOlder, loading, error, retryDirection, open, reset, complete, load, suspend }
}
