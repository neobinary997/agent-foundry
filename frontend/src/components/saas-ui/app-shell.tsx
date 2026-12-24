import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Menu } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent } from '@/components/ui/dialog'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { ModalHeader } from './form-dialog'

type ShellProps = {
  brand: ReactNode
  tools?: ReactNode
  navigation: (collapsed: boolean) => ReactNode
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
  const [menuOpen, setMenuOpen] = useState(false)
  const toggle = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const query = window.matchMedia('(width < 48rem)')
    function sync() {
      setMenuOpen(false)
      setMobile(query.matches)
    }
    sync()
    query.addEventListener('change', sync)
    return () => query.removeEventListener('change', sync)
  }, [])

  const label = mobile ? labels.menu : collapsed ? labels.expand : labels.collapse
  const nav = <nav aria-label={labels.menu} className='su-nav'>{navigation(!mobile && collapsed)}</nav>

  return (
    <div className='su-shell' data-rail={!mobile && collapsed}>
      <a className='su-skip' href={'#' + id}>{labels.skip}</a>
      <header className='su-header'>
        <Tooltip>
          <TooltipTrigger
            ref={toggle}
            render={<Button variant='ghost' size='icon' />}
            aria-label={label}
            aria-expanded={mobile ? menuOpen : !collapsed}
            aria-haspopup={mobile ? 'dialog' : undefined}
            onClick={() => mobile ? setMenuOpen(true) : setCollapsed(!collapsed)}
          >
            <Menu size={16} aria-hidden='true' />
          </TooltipTrigger>
          <TooltipContent>{label}</TooltipContent>
        </Tooltip>
        <div className='su-brand'>{brand}</div>
        <div className='su-header-tools'>{tools}</div>
      </header>
      {mobile ? (
        <Dialog open={menuOpen} onOpenChange={setMenuOpen}>
          <DialogContent className='su-dialog su-mobile max-h-[calc(100dvh-2rem)] gap-0 p-0' showCloseButton={false}
            finalFocus={toggle}
            onClick={(event) => {
              if (event.target instanceof Element && event.target.closest('a[href]')) setMenuOpen(false)
            }}>
            <ModalHeader title={labels.menu} closeLabel={labels.close} />
            {nav}
          </DialogContent>
        </Dialog>
      ) : nav}
      <main id={id} tabIndex={-1} className='su-main'>{children}</main>
    </div>
  )
}
