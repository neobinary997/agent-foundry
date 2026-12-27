import { flushSync } from 'react-dom'
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Square, X } from 'lucide-react'
import { useBlocker } from 'react-router'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Spinner } from '@/components/ui/spinner'
import { Switch } from '@/components/ui/switch'
import { ConfirmDialog } from './confirm-dialog'

export type DialogTab = {
  id: string
  label: string
  count?: number
}

type DialogProps = {
  size?: 'small' | 'medium' | 'large'
  title: ReactNode
  description?: ReactNode
  open: boolean
  saving: boolean
  saveDisabled?: boolean
  allowCloseWhileBusy?: boolean
  onCancelOperation?: () => void
  cancelOperationLabel?: string
  error?: ReactNode
  tabs?: readonly DialogTab[]
  activeTab?: string
  onTabChange?: (tabId: string) => void
  labels: { cancel: string; save: string; saving: string }
  onClose: () => void
  onSave: () => void
  children: ReactNode
}

export function ModalHeader({
  title,
  description,
  busy,
  closeLabel = '关闭',
}: {
  title: ReactNode
  description?: ReactNode
  busy?: boolean
  closeLabel?: string
}) {
  return (
    <DialogHeader className='su-modal-header flex-row text-left'>
      <div className='min-w-0 flex-1'>
        <DialogTitle>{title}</DialogTitle>
        {description && <DialogDescription>{description}</DialogDescription>}
      </div>
      <DialogClose disabled={busy} render={<Button variant='ghost' size='icon-sm' aria-label={closeLabel} />}>
        <X className='size-4' aria-hidden='true' />
      </DialogClose>
    </DialogHeader>
  )
}

export function DialogFrame({
  open,
  title,
  description,
  saving,
  saveDisabled,
  allowCloseWhileBusy = false,
  onCancelOperation,
  cancelOperationLabel = '取消',
  labels,
  error,
  tabs,
  activeTab,
  onTabChange,
  onClose,
  onSave,
  children,
  size = 'medium',
  confirmation,
}: DialogProps & { confirmation?: ReactNode }) {
  const dialog = useRef<HTMLDivElement>(null)
  const lockClose = saving && !allowCloseWhileBusy
  useEffect(() => {
    if (error) dialog.current?.querySelector<HTMLElement>('[role=alert]')?.focus()
  }, [error])

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next && !lockClose) onClose()
      }}
    >
      <DialogContent
        ref={dialog}
        className='su-modal'
        data-size={size}
        showCloseButton={false}
        initialFocus={() =>
          dialog.current?.querySelector<HTMLElement>(
            'fieldset :is(input:not([type=hidden], [aria-hidden]), [role=combobox], textarea):enabled',
          ) ?? true
        }
      >
        <form
          className='su-modal-form'
          aria-busy={saving}
          onSubmit={(event) => {
            event.preventDefault()
            if (!saving && !saveDisabled) onSave()
          }}
        >
          <ModalHeader title={title} description={description} busy={lockClose} />
          {tabs && tabs.length > 0 && (
            <div className='su-modal-tabs' role='tablist'>
              {tabs.map((tab) => {
                const selected = tab.id === activeTab
                return (
                  <button
                    key={tab.id}
                    type='button'
                    role='tab'
                    aria-selected={selected}
                    className='su-modal-tab'
                    onClick={() => onTabChange?.(tab.id)}
                  >
                    <span>{tab.label}</span>
                    {tab.count != null && tab.count > 0 && <span className='su-modal-tab-count'>{tab.count}</span>}
                  </button>
                )
              })}
            </div>
          )}
          <div className='su-scroll su-modal-body'>
            {error && (
              <Alert variant='destructive' className='af-alert-box' tabIndex={-1}>
                {error}
              </Alert>
            )}
            <fieldset disabled={saving} inert={saving} className='su-modal-fields'>
              {children}
            </fieldset>
          </div>
          <DialogFooter className='su-footer su-modal-footer m-0 flex-row'>
            <DialogClose disabled={lockClose} render={<Button type='button' variant='outline' />}>
              {labels.cancel}
            </DialogClose>
            {saving && onCancelOperation ? (
              <Button type='button' variant='destructive' onClick={onCancelOperation}>
                <Square className='size-3.5' aria-hidden='true' />
                {cancelOperationLabel}
              </Button>
            ) : (
              labels.save && (
                <Button type='submit' disabled={saving || saveDisabled}>
                  {saving && <Spinner className='size-3.5' aria-hidden='true' />}
                  {saving ? labels.saving : labels.save}
                </Button>
              )
            )}
          </DialogFooter>
        </form>
      </DialogContent>
      {confirmation}
    </Dialog>
  )
}

export function DialogTabPanel({
  id,
  activeTab,
  onReveal,
  children,
}: {
  id: string
  activeTab: string
  onReveal: (tabId: string) => void
  children: ReactNode
}) {
  const active = id === activeTab
  return (
    <div
      role='tabpanel'
      hidden={!active}
      onInvalidCapture={() => {
        if (!active) flushSync(() => onReveal(id))
      }}
    >
      {children}
    </div>
  )
}

export function FormDialog({ dirty = false, ...props }: DialogProps & { dirty?: boolean }) {
  const { open, saving, onClose } = props
  const [confirmClose, setConfirmClose] = useState(false)
  const guarded = open && (saving || dirty)
  const blocker = useBlocker(
    ({ currentLocation, nextLocation, historyAction }) =>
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
    <DialogFrame
      {...props}
      onClose={requestClose}
      confirmation={
        <ConfirmDialog
          open={open && !saving && (confirmClose || blocker.state === 'blocked')}
          title='放弃修改？'
          description='尚未保存的修改将丢失。'
          confirmLabel='放弃修改'
          cancelLabel='继续编辑'
          onConfirm={discard}
          onCancel={cancelConfirm}
        />
      }
    />
  )
}

export function FieldGroup({
  title,
  summary,
  children,
  paired,
}: {
  paired?: boolean
  title: ReactNode
  summary?: ReactNode
  children: ReactNode
}) {
  const [expanded, setExpanded] = useState(false)
  const fields = <div className={'su-group-fields' + (paired ? ' su-field-pair' : '')}>{children}</div>
  if (summary != null) {
    return (
      <Collapsible className='su-field-group su-field-details' open={expanded} onOpenChange={setExpanded}>
        <CollapsibleTrigger>
          <span>
            {title}
            <small>{summary}</small>
          </span>
        </CollapsibleTrigger>
        {/* 保留折叠字段的原生校验，在浏览器定位无效字段前展开。 */}
        <CollapsibleContent
          keepMounted
          onInvalidCapture={() => {
            if (!expanded) flushSync(() => setExpanded(true))
          }}
        >
          {fields}
        </CollapsibleContent>
      </Collapsible>
    )
  }
  return (
    <section className='su-field-group'>
      <h3>{title}</h3>
      {fields}
    </section>
  )
}

export function SwitchField({
  label,
  hint,
  checked,
  onChange,
}: {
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
      <Switch
        aria-label={label}
        aria-describedby={hint ? hintId : undefined}
        checked={checked}
        onCheckedChange={onChange}
      />
    </div>
  )
}
