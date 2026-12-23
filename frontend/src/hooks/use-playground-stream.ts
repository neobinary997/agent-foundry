import { useCallback, useEffect, useRef, useState } from 'react'
import { cancelPlaygroundRun } from '../api/playground'
import type { ReplyStep, ReplyTool } from '../utils/playground-messages'

export type StreamMetrics = {
  runId: number
  steps: number
  promptTokens: number
  completionTokens: number
}

export type PlaygroundStreamState = {
  streaming: boolean
  runId: number | null
  step: number
  steps: ReplyStep[]
  metrics: StreamMetrics | null
  error: string | null
}

const INITIAL_STATE: PlaygroundStreamState = {
  streaming: false,
  runId: null,
  step: 0,
  steps: [],
  metrics: null,
  error: null,
}

type StreamOptions = {
  agentId: number
  sessionKey: string
  message: string
}

export function usePlaygroundStream() {
  const [state, setState] = useState<PlaygroundStreamState>(INITIAL_STATE)
  const controllerRef = useRef<AbortController | null>(null)
  const runIdRef = useRef<number | null>(null)
  const generationRef = useRef(0)

  const reset = useCallback(() => {
    generationRef.current++
    controllerRef.current?.abort()
    controllerRef.current = null
    runIdRef.current = null
    setState(INITIAL_STATE)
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

    setState({ ...INITIAL_STATE, streaming: true })

    function updateStep(update: (step: ReplyStep) => ReplyStep) {
      setState((prev) => {
        const last = prev.steps.at(-1) ?? { text: '', reasoning: '', tools: [] }
        return { ...prev, steps: [...prev.steps.slice(0, -1), update(last)] }
      })
    }

    try {
      const response = await fetch('/api/playground/chat/stream', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'text/event-stream, application/json',
        },
        body: JSON.stringify({ agentId, sessionKey, message }),
        signal: controller.signal,
      })

      if (controller.signal.aborted) return
      if (!response.ok) {
        let errMessage = `请求失败 (HTTP ${response.status})`
        try {
          const payload = (await response.json()) as { message?: string }
          if (payload?.message) errMessage = payload.message
        } catch {
          // ignore non-json error body
        }
        if (controller.signal.aborted) return
        setState((prev) => ({ ...prev, streaming: false, error: errMessage }))
        return
      }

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

        switch (eventName) {
          case 'session_info':
          case 'run_started': {
            const runId = Number(parsed.runId)
            if (Number.isFinite(runId)) {
              runIdRef.current = runId
              setState((prev) => ({ ...prev, runId }))
            }
            break
          }
          case 'step_started': {
            const step = Number(parsed.step ?? 0)
            setState((prev) => ({
              ...prev,
              step,
              steps: [...prev.steps, { text: '', reasoning: '', tools: [] }],
            }))
            break
          }
          case 'reasoning_delta': {
            const delta = String(parsed.delta ?? '')
            if (delta) {
              updateStep((current) => ({ ...current, reasoning: current.reasoning + delta }))
            }
            break
          }
          case 'text_delta': {
            const delta = String(parsed.delta ?? '')
            if (delta) {
              updateStep((current) => ({ ...current, text: current.text + delta }))
            }
            break
          }
          case 'tool_call_started': {
            const item: ReplyTool = {
              toolCallId: String(parsed.toolCallId ?? ''),
              displayName: String(parsed.displayName ?? 'tool'),
              argumentsJson: String(parsed.argumentsJson ?? '{}'),
              status: 'running',
            }
            updateStep((current) => ({ ...current, tools: [...current.tools, item] }))
            break
          }
          case 'tool_call_finished': {
            const toolCallId = String(parsed.toolCallId ?? '')
            const isError = Boolean(parsed.isError)
            const durationMs = Number(parsed.durationMs ?? 0)
            const preview = String(parsed.preview ?? '')
            updateStep((current) => ({
              ...current,
              tools: current.tools.map((tool) =>
                tool.toolCallId === toolCallId && tool.status === 'running'
                  ? { ...tool, status: isError ? 'error' : 'success', durationMs, preview }
                  : tool,
              ),
            }))
            break
          }
          case 'run_completed': {
            const metrics: StreamMetrics = {
              runId: Number(parsed.runId ?? runIdRef.current ?? 0),
              steps: Number(parsed.steps ?? 0),
              promptTokens: Number(parsed.promptTokens ?? 0),
              completionTokens: Number(parsed.completionTokens ?? 0),
            }
            const finalText = typeof parsed.finalText === 'string' ? parsed.finalText : undefined
            if (finalText) updateStep((current) => ({ ...current, text: finalText }))
            setState((prev) => ({ ...prev, streaming: false, metrics }))
            break
          }
          case 'run_failed': {
            const userMessage = String(parsed.userMessage ?? '执行失败')
            setState((prev) => ({
              ...prev,
              streaming: false,
              error: userMessage,
            }))
            break
          }
          default:
            break
        }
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
