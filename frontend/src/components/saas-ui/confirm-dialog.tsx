import { useLayoutEffect, useId, useRef } from 'react'

type ConfirmDialogProps = {
  open: boolean
  title: string
  description: string
  confirmLabel: string
  cancelLabel?: string
  danger?: boolean
  busy?: boolean
  onConfirm: () => void
  onCancel: () => void
}

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel,
  cancelLabel = '取消',
  danger = true,
  busy = false,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const cancelBtnRef = useRef<HTMLButtonElement>(null)
  const titleId = useId()
  const descId = useId()

  useLayoutEffect(() => {
    const node = dialogRef.current
    if (!node || !open) return
    node.showModal()
    if (danger) {
      cancelBtnRef.current?.focus()
    }
    return () => node.close()
  }, [open, danger])

  return (
    <dialog
      ref={dialogRef}
      className='af-confirm-dialog'
      aria-labelledby={titleId}
      aria-describedby={descId}
      onCancel={(event) => {
        event.preventDefault()
        if (!busy) onCancel()
      }}
    >
      <h2 id={titleId}>{title}</h2>
      <p id={descId}>{description}</p>
      <div className='af-confirm-actions'>
        <button
          ref={cancelBtnRef}
          type='button'
          disabled={busy}
          onClick={onCancel}
        >
          {cancelLabel}
        </button>
        <button
          type='button'
          disabled={busy}
          className={danger ? 'af-btn-danger-solid' : 'su-primary'}
          onClick={onConfirm}
        >
          {busy ? '处理中...' : confirmLabel}
        </button>
      </div>
    </dialog>
  )
}
