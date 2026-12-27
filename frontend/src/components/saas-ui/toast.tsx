import { useEffect, useState } from 'react'
import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react'

type ToastTone = 'success' | 'error' | 'info'

type ToastItem = {
  id: number
  tone: ToastTone
  message: string
}

type Listener = (items: ToastItem[]) => void

let counter = 0
let items: ToastItem[] = []
const listeners = new Set<Listener>()
const timers = new Map<number, number>()

function emit() {
  for (const listener of listeners) listener(items)
}

function dismiss(id: number) {
  const timer = timers.get(id)
  if (timer !== undefined) {
    window.clearTimeout(timer)
    timers.delete(id)
  }
  const next = items.filter((item) => item.id !== id)
  if (next.length !== items.length) {
    items = next
    emit()
  }
}

function push(tone: ToastTone, message: string, durationMs = 3600) {
  if (!message.trim()) return
  const id = ++counter
  items = [...items.slice(-3), { id, tone, message }]
  emit()
  if (typeof window !== 'undefined' && durationMs > 0) {
    const timer = window.setTimeout(() => dismiss(id), durationMs)
    timers.set(id, timer)
  }
}

export const toast = {
  success: (message: string) => push('success', message),
  error: (message: string) => push('error', message, 5200),
  info: (message: string) => push('info', message),
  dismiss,
}

export function Toaster() {
  const [list, setList] = useState<ToastItem[]>(items)

  useEffect(() => {
    listeners.add(setList)
    setList(items)
    return () => {
      listeners.delete(setList)
    }
  }, [])

  if (!list.length) return null

  return (
    <div
      aria-live='polite'
      className='pointer-events-none fixed right-4 bottom-4 z-70 flex w-[min(24rem,calc(100vw-2rem))] flex-col gap-2'
    >
      {list.map((item) => (
        <div
          key={item.id}
          role={item.tone === 'error' ? 'alert' : 'status'}
          className='saas-ui-enter pointer-events-auto flex items-start gap-2.5 rounded-xl border border-(--border-strong) bg-popover px-3.5 py-2.5 text-[0.8125rem] text-popover-foreground shadow-(--shadow-md)'
        >
          {item.tone === 'success' && <CheckCircle2 className='mt-0.5 size-4 shrink-0 text-(--success)' aria-hidden='true' />}
          {item.tone === 'error' && <AlertCircle className='mt-0.5 size-4 shrink-0 text-destructive' aria-hidden='true' />}
          {item.tone === 'info' && <Info className='mt-0.5 size-4 shrink-0 text-(--brand)' aria-hidden='true' />}
          <span className='min-w-0 flex-1 leading-relaxed'>{item.message}</span>
          <button
            type='button'
            aria-label='关闭提示'
            onClick={() => dismiss(item.id)}
            className='rounded-md p-0.5 text-muted-foreground transition-colors hover:bg-accent hover:text-foreground'
          >
            <X className='size-3.5' aria-hidden='true' />
          </button>
        </div>
      ))}
    </div>
  )
}
