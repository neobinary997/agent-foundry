import { useCallback, useEffect, useRef, useState } from 'react'
import { cancelPlaygroundRun } from '../api/playground'
import { getRunDetail } from '../api/runs'
import { apiStream } from '../api/client'
import {
  applyPlaygroundStreamEvent,
  confirmedOutcome,
  createStreamBatch,
  INITIAL_STREAM_STATE,
  type PlaygroundStreamState,
  type StreamMetrics,
} from '../utils/playground-stream'

export type { PlaygroundStreamState, StreamMetrics }

type StreamOptions = {
  agentId: number
  sessionKey?: string
  message: string
}

export function usePlaygroundStream() {
  const [state, setState] = useState<PlaygroundStreamState>(INITIAL_STREAM_STATE)
  const controllerRef = useRef<AbortController | null>(null)
  const runIdRef = useRef<number | null>(null)
  const batchRef = useRef<ReturnType<typeof createStreamBatch> | null>(null)

  const abort = useCallback(() => {
    controllerRef.current?.abort()
    controllerRef.current = null
    batchRef.current?.flush()
    batchRef.current = null
  }, [])

  const reset = useCallback(() => {
    abort()
    runIdRef.current = null
    setState(INITIAL_STREAM_STATE)
  }, [abort])

  useEffect(() => abort, [abort])

  const confirm = useCallback(async (cancel = false) => {
    const runId = runIdRef.current
    const controller = new AbortController()
    controllerRef.current?.abort()
    controllerRef.current = controller
    const { signal } = controller
    setState(prev => ({ ...prev, checking: true, confirming: true, streaming: false }))
    if (runId == null) return
    if (cancel) {
      try {
        const { cancelled } = await cancelPlaygroundRun(runId)
        if (!signal.aborted && cancelled) {
          setState(prev => ({ ...prev, error: '已请求停止，正在确认运行状态…' }))
        }
      } catch {
        // The cancellation response may be lost. Query the persisted outcome either way.
      }
    }
    for (let attempt = 0; attempt < 5 && !signal.aborted; attempt++) {
      if (attempt) await new Promise(resolve => setTimeout(resolve, 500))
      if (signal.aborted) return
      try {
        const detail = await getRunDetail(runId, signal)
        if (signal.aborted) return
        const outcome = confirmedOutcome(detail)
        if (!outcome) continue
        setState(outcome)
        return
      } catch {
        break
      }
    }
    if (!signal.aborted) {
      setState(prev => ({ ...prev, checking: false, error: '运行状态未确认，请重新查询' }))
    }
  }, [])

  const stop = useCallback(() => {
    batchRef.current?.flush()
    abort()
    const known = runIdRef.current != null
    setState(prev => ({
      ...prev,
      streaming: false,
      confirming: known,
      error: known ? '正在确认停止状态…' : '已断开输出，未能确认后端停止状态',
    }))
    if (known) void confirm(true)
  }, [abort, confirm])

  const sendMessage = useCallback(async ({ agentId, sessionKey, message }: StreamOptions) => {
    abort()
    const controller = new AbortController()
    const { signal } = controller
    controllerRef.current = controller
    runIdRef.current = null
    setState({ ...INITIAL_STREAM_STATE, streaming: true, sessionKey })
    let terminal = false
    const batch = createStreamBatch(({ name, data }) => {
      if (signal.aborted || terminal) return
      if (name === 'session_info' || name === 'run_started') {
        const id = Number(data.runId)
        if (Number.isSafeInteger(id) && id > 0) runIdRef.current = id
      }
      terminal = name === 'run_completed' || name === 'run_failed'
      setState(prev => applyPlaygroundStreamEvent(prev, name, data))
    })
    batchRef.current = batch

    try {
      const response = await apiStream('/api/playground/chat/stream', {
        method: 'POST',
        body: { agentId, sessionKey, message },
        signal,
      })
      if (signal.aborted) return
      if (!response.body) throw new Error('浏览器不支持流式响应读取')
      const reader = response.body.getReader()
      const decoder = new TextDecoder('utf-8')
      let buffer = ''
      function dispatchFrame(rawFrame: string) {
        let name = 'message'
        const dataLines: string[] = []
        for (const line of rawFrame.split(/\r?\n/)) {
          if (line.startsWith('event:')) name = line.slice(6).trim()
          else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart())
        }
        if (!dataLines.length) return
        try {
          const data = JSON.parse(dataLines.join('\n')) as Record<string, unknown>
          if (data && typeof data === 'object') batch.push({ name, data })
        } catch {
          // Ignore malformed frames. A missing terminal event still requires confirmation.
        }
      }
      while (!terminal) {
        const { done, value } = await reader.read()
        if (signal.aborted) return
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const frames = buffer.split(/\r?\n\r?\n/)
        buffer = frames.pop() ?? ''
        for (const frame of frames) dispatchFrame(frame)
      }
      if (terminal) {
        void reader.cancel().catch(() => {})
        return
      }
      buffer += decoder.decode()
      if (buffer.trim()) dispatchFrame(buffer)
      if (!terminal) throw new Error('流式连接已中断')
    } catch (err) {
      if (signal.aborted || terminal) return
      batch.flush()
      const known = runIdRef.current != null
      setState(prev => ({
        ...prev,
        streaming: false,
        confirming: known,
        error: err instanceof Error ? err.message : '流式连接异常中断',
      }))
      if (known) void confirm()
    } finally {
      if (batchRef.current === batch) {
        batch.flush()
        batchRef.current = null
      }
      if (controllerRef.current === controller) controllerRef.current = null
    }
  }, [abort, confirm])

  return { state, sendMessage, stop, reset, confirm }
}
