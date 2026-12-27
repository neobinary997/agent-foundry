import { useCallback, useEffect, useRef, useState } from 'react'
import { cancelPlaygroundRun } from '../api/playground'
import { apiStream } from '../api/client'
import {
  applyPlaygroundStreamEvent,
  INITIAL_STREAM_STATE,
  type PlaygroundStreamState,
  type StreamMetrics,
} from '../utils/playground-stream'

export type { PlaygroundStreamState, StreamMetrics }

type StreamOptions = {
  agentId: number
  sessionKey: string
  message: string
}

export function usePlaygroundStream() {
  const [state, setState] = useState<PlaygroundStreamState>(INITIAL_STREAM_STATE)
  const controllerRef = useRef<AbortController | null>(null)
  const runIdRef = useRef<number | null>(null)
  const generationRef = useRef(0)

  const reset = useCallback(() => {
    generationRef.current++
    controllerRef.current?.abort()
    controllerRef.current = null
    runIdRef.current = null
    setState(INITIAL_STREAM_STATE)
  }, [])

  const stop = useCallback(() => {
    const generation = ++generationRef.current
    const activeRunId = runIdRef.current
    controllerRef.current?.abort()
    controllerRef.current = null
    const unconfirmed = '已断开输出，未能确认后端停止状态'
    setState((prev) => ({
      ...prev,
      streaming: false,
      error: unconfirmed,
    }))
    if (activeRunId != null) {
      void cancelPlaygroundRun(activeRunId).then(
        ({ cancelled }) => {
          if (generationRef.current !== generation) return
          setState((prev) => generationRef.current === generation
            ? { ...prev, error: cancelled ? '已请求停止生成' : unconfirmed }
            : prev)
        },
        () => {
          if (generationRef.current !== generation) return
          setState((prev) => generationRef.current === generation ? { ...prev, error: unconfirmed } : prev)
        },
      )
    }
  }, [])

  useEffect(() => () => {
    generationRef.current++
    controllerRef.current?.abort()
    controllerRef.current = null
  }, [])

  const sendMessage = useCallback(async ({
    agentId,
    sessionKey,
    message,
  }: StreamOptions) => {
    generationRef.current++
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    runIdRef.current = null

    setState({ ...INITIAL_STREAM_STATE, streaming: true })

    try {
      const response = await apiStream('/api/playground/chat/stream', {
        method: 'POST',
        body: { agentId, sessionKey, message },
        signal: controller.signal,
      })

      if (controller.signal.aborted) return
      if (!response.body) {
        setState((prev) => ({ ...prev, streaming: false, error: '浏览器不支持流式响应读取' }))
        return
      }

      const reader = response.body.getReader()
      const decoder = new TextDecoder('utf-8')
      let buffer = ''

      const dispatchFrame = (rawFrame: string) => {
        const lines = rawFrame.split(/\r?\n/)
        let eventName = 'message'
        const dataLines: string[] = []
        for (const line of lines) {
          if (line.startsWith('event:')) {
            eventName = line.slice(6).trim()
          } else if (line.startsWith('data:')) {
            dataLines.push(line.slice(5).trimStart())
          }
        }
        if (dataLines.length === 0) return
        const dataStr = dataLines.join('\n')
        let parsed: Record<string, unknown>
        try {
          parsed = JSON.parse(dataStr) as Record<string, unknown>
        } catch {
          return
        }

        if (eventName === 'session_info' || eventName === 'run_started') {
          const runId = Number(parsed.runId)
          if (Number.isFinite(runId)) {
            runIdRef.current = runId
          }
        }
        setState((prev) => applyPlaygroundStreamEvent(prev, eventName, parsed))
      }

      while (true) {
        const { done, value } = await reader.read()
        if (controller.signal.aborted) return
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const frames = buffer.split(/\r?\n\r?\n/)
        buffer = frames.pop() ?? ''
        for (const frame of frames) {
          if (frame.trim()) dispatchFrame(frame)
        }
      }

      buffer += decoder.decode()
      if (buffer.trim()) {
        dispatchFrame(buffer)
      }

      setState((prev) => (prev.streaming ? { ...prev, streaming: false, error: '流式连接已中断' } : prev))
    } catch (err) {
      if (controller.signal.aborted) {
        return
      }
      setState((prev) => ({
        ...prev,
        streaming: false,
        error: err instanceof Error ? err.message : '流式连接异常中断',
      }))
    } finally {
      if (controllerRef.current === controller) {
        controllerRef.current = null
      }
    }
  }, [])

  return { state, sendMessage, stop, reset }
}
