import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Menu, X } from 'lucide-react'

type ShellProps = {
  brand: ReactNode
  tools?: ReactNode
  navigation: ReactNode
  labels: {
    menu: string
    close: string
    skip: string
    collapse: string
    expand: string
  }
  children: ReactNode
}

export function AppShell({ brand, tools, navigation, labels, children }: ShellProps) {
  const id = useId()
  const [collapsed, setCollapsed] = useState(false)
  const [mobile, setMobile] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  const toggle = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const query = window.matchMedia('(width < 48rem)')
    function sync() {
      dialog.current?.close()
      setMobile(query.matches)
    }
    sync()
    query.addEventListener('change', sync)
    return () => query.removeEventListener('change', sync)
  }, [])

  const label = mobile ? labels.menu : collapsed ? labels.expand : labels.collapse
  const nav = <nav aria-label={labels.menu} className='su-nav'>{navigation}</nav>

  return (
    <div className='su-shell' data-rail={!mobile && collapsed}>
      <a className='su-skip' href={'#' + id}>{labels.skip}</a>
      <header className='su-header'>
        <button
          ref={toggle}
          type='button'
          className='su-icon-button su-nav-toggle'
          aria-label={label}
          data-tooltip={label}
          aria-expanded={mobile ? undefined : !collapsed}
          aria-haspopup={mobile ? 'dialog' : undefined}
          onClick={() => mobile ? dialog.current?.showModal() : setCollapsed(!collapsed)}
        >
          <Menu size={16} aria-hidden='true' />
        </button>
        <div className='su-brand'>{brand}</div>
        <div className='su-header-tools'>{tools}</div>
      </header>
      {mobile ? (
        <dialog
          className='su-dialog su-mobile' closedby='any'
          aria-label={labels.menu}
          ref={dialog}
          onClose={() => toggle.current?.focus()}
          onClick={(event) => {
            if (event.target instanceof Element && event.target.closest('a[href]')) dialog.current?.close()
          }}
        >
          <header className='su-modal-header'>
            <h2>{labels.menu}</h2>
            <button type='button' className='su-icon-button' aria-label={labels.close} onClick={() => dialog.current?.close()}>
              <X size={18} aria-hidden='true' />
            </button>
          </header>
          {nav}
        </dialog>
      ) : nav}
      <main id={id} tabIndex={-1} className='su-main'>{children}</main>
    </div>
  )
}
