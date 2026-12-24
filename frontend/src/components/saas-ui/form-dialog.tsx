import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { useBlocker } from 'react-router'
import { ConfirmDialog } from './confirm-dialog'

type DialogProps = {
  size?: 'small' | 'medium' | 'large'
  title: ReactNode
  description?: ReactNode
  open: boolean
  saving: boolean
  saveDisabled?: boolean
  error?: ReactNode
  labels: { cancel: string; save: string; saving: string }
  onClose: () => void
  onSave: () => void
  children: ReactNode
}

export function DialogFrame({
  open, title, description, saving, saveDisabled, labels, error, onClose, onSave, children, size = 'medium',
}: DialogProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const id = useId()
  useLayoutEffect(() => {
    const node = dialog.current
    if (!node || !open) return
    const trigger = document.activeElement
    node.showModal()
    node.querySelector<HTMLElement>('fieldset :is(input:not([type=hidden], [aria-hidden]), .su-select, textarea):enabled')
      ?.focus({ preventScroll: true })
    return () => {
      node.close()
      // The confirmation and the dialog can close in the same render.
      queueMicrotask(() => {
        const focus = document.activeElement
        if (trigger instanceof HTMLElement && (focus === document.body || focus?.closest('dialog:not([open])'))) {
          trigger.focus({ preventScroll: true })
        }
      })
    }
  }, [open])

  useEffect(() => {
    if (error) dialog.current?.querySelector<HTMLElement>('[role=alert]')?.focus()
  }, [error])

  return (
    <dialog
      ref={dialog}
      className='su-dialog su-modal'
      data-size={size}
      closedby={saving ? 'none' : 'any'}
      aria-labelledby={id}
      onCancel={(event) => {
        event.preventDefault()
        if (!saving) onClose()
      }}
    >
      {open && (
        <form
          className='su-modal-form'
          aria-busy={saving}
          onSubmit={(event) => {
            event.preventDefault()
            if (!saving && !saveDisabled) onSave()
          }}
          onInvalidCapture={(event) => {
            const group = (event.target as HTMLElement).closest('details')
            if (group) group.open = true
          }}
        >
          <header className='su-modal-header'>
            <div>
              <h2 id={id}>{title}</h2>
              {description && <p>{description}</p>}
            </div>
            <button type='button' className='su-icon-button' aria-label='关闭' disabled={saving} onClick={onClose}>
              <X size={18} aria-hidden='true' />
            </button>
          </header>
          <div className='su-scroll su-modal-body'>
            {error && <div className='af-alert-box' role='alert' tabIndex={-1}>{error}</div>}
            <fieldset disabled={saving} className='su-modal-fields'>{children}</fieldset>
          </div>
          <footer className='su-footer su-modal-footer'>
            <button type='button' disabled={saving} onClick={onClose}>{labels.cancel}</button>
            {labels.save && <button type='submit' className='su-primary' disabled={saving || saveDisabled}>
              {saving ? labels.saving : labels.save}
            </button>}
          </footer>
        </form>
      )}
    </dialog>
  )
}

export function FormDialog({ dirty = false, ...props }: DialogProps & { dirty?: boolean }) {
  const { open, saving, onClose } = props
  const [confirmClose, setConfirmClose] = useState(false)
  const guarded = open && (saving || dirty)
  const blocker = useBlocker(({ currentLocation, nextLocation, historyAction }) =>
    guarded && (historyAction !== 'REPLACE' || currentLocation.pathname !== nextLocation.pathname),
  )
  useEffect(() => {
    if (!guarded) return
    function handleUnload(event: BeforeUnloadEvent) {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', handleUnload)
    return () => window.removeEventListener('beforeunload', handleUnload)
  }, [guarded])

  useEffect(() => {
    if ((!open || saving) && blocker.state === 'blocked') blocker.reset()
  }, [blocker, open, saving])

  function requestClose() {
    if (dirty) setConfirmClose(true)
    else onClose()
  }

  function cancelConfirm() {
    setConfirmClose(false)
    if (blocker.state === 'blocked') blocker.reset()
  }

  function discard() {
    setConfirmClose(false)
    if (blocker.state === 'blocked') blocker.proceed()
    else onClose()
  }

  return (
    <>
      <DialogFrame {...props} onClose={requestClose} />
      <ConfirmDialog
        open={open && !saving && (confirmClose || blocker.state === 'blocked')}
        title='放弃修改？'
        description='尚未保存的修改将丢失。'
        confirmLabel='放弃修改'
        cancelLabel='继续编辑'
        onConfirm={discard}
        onCancel={cancelConfirm}
      />
    </>
  )
}

export function FieldGroup({ title, summary, children, paired }: {
  paired?: boolean
  title: ReactNode
  summary?: ReactNode
  children: ReactNode
}) {
  const fields = <div className={'su-group-fields' + (paired ? ' su-field-pair' : '')}>{children}</div>
  if (summary != null) {
    return (
      <details className='su-field-group su-field-details'>
        <summary><span>{title}<small>{summary}</small></span></summary>
        {fields}
      </details>
    )
  }
  return (
    <section className='su-field-group'>
      <h3>{title}</h3>
      {fields}
    </section>
  )
}

export function SwitchField({ label, hint, checked, onChange }: {
  label: string
  hint?: string
  checked: boolean
  onChange: (checked: boolean) => void
}) {
  const hintId = useId()
  return (
    <div className='su-switch-field'>
      <div>
        <span>{label}</span>
        {hint && <small id={hintId}>{hint}</small>}
      </div>
      <button type='button' role='switch' aria-label={label} aria-describedby={hint ? hintId : undefined}
        aria-checked={checked} onClick={() => onChange(!checked)}>
        <span />
      </button>
    </div>
  )
}
