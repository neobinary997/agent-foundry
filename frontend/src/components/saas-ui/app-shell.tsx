import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Menu, PanelLeftClose, PanelLeftOpen } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent } from '@/components/ui/dialog'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { ModalHeader } from './form-dialog'

const RAIL_STORAGE_KEY = 'af-sidebar-collapsed'

function readInitialRail(): boolean {
  try {
    return typeof window !== 'undefined' && window.localStorage.getItem(RAIL_STORAGE_KEY) === '1'
  } catch {
    return false
  }
}

type ShellProps = {
  brand: ReactNode
  sidebarSearch?: (collapsed: boolean) => ReactNode
  sidebarFooter?: (collapsed: boolean) => ReactNode
  topbarLeft?: ReactNode
  topbarRight?: ReactNode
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

export function AppShell({
  brand,
  sidebarSearch,
  sidebarFooter,
  topbarLeft,
  topbarRight,
  navigation,
  labels,
  children,
}: ShellProps) {
  const id = useId()
  const [collapsed, setCollapsed] = useState(readInitialRail)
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

  function handleToggleRail() {
    if (mobile) {
      setMenuOpen(true)
      return
    }
    setCollapsed((prev) => {
      const next = !prev
      try {
        window.localStorage.setItem(RAIL_STORAGE_KEY, next ? '1' : '0')
      } catch {
        // Ignore restricted storage.
      }
      return next
    })
  }

  const rail = !mobile && collapsed
  const collapseLabel = mobile ? labels.menu : collapsed ? labels.expand : labels.collapse
  const nav = (
    <nav aria-label={labels.menu} className='su-nav'>
      {navigation(rail)}
    </nav>
  )

  return (
    <div className='su-shell' data-rail={rail}>
      <a className='su-skip' href={'#' + id}>
        {labels.skip}
      </a>

      {!mobile && (
        <aside className='su-sidebar' aria-label='工作区侧栏'>
          <div className='su-sidebar-top'>
            <div className='su-brand'>{brand}</div>
            <Tooltip>
              <TooltipTrigger
                ref={toggle}
                render={<Button variant='ghost' size='icon-sm' className='text-muted-foreground hover:text-foreground' />}
                aria-label={collapseLabel}
                aria-expanded={!collapsed}
                onClick={handleToggleRail}
              >
                {collapsed ? <PanelLeftOpen className='size-4' aria-hidden='true' /> : <PanelLeftClose className='size-4' aria-hidden='true' />}
              </TooltipTrigger>
              <TooltipContent side={collapsed ? 'right' : 'bottom'}>{collapseLabel}</TooltipContent>
            </Tooltip>
          </div>
          {sidebarSearch?.(rail)}
          {nav}
          {sidebarFooter && <div className='su-sidebar-foot'>{sidebarFooter(rail)}</div>}
        </aside>
      )}

      {mobile && (
        <Dialog open={menuOpen} onOpenChange={setMenuOpen}>
          <DialogContent
            className='su-dialog su-mobile max-h-[calc(100dvh-2rem)] gap-0 p-0'
            showCloseButton={false}
            finalFocus={toggle}
            onClick={(event) => {
              if (event.target instanceof Element && event.target.closest('a[href]')) setMenuOpen(false)
            }}
          >
            <ModalHeader title={labels.menu} closeLabel={labels.close} />
            {nav}
            {sidebarFooter && <div className='border-t border-border p-3'>{sidebarFooter(false)}</div>}
          </DialogContent>
        </Dialog>
      )}

      <div className='su-workspace'>
        <div className='su-main-frame'>
          <header className='su-topbar'>
            {mobile && (
              <Button
                ref={toggle}
                variant='ghost'
                size='icon-sm'
                aria-label={labels.menu}
                aria-expanded={menuOpen}
                aria-haspopup='dialog'
                onClick={() => setMenuOpen(true)}
              >
                <Menu className='size-4' aria-hidden='true' />
              </Button>
            )}
            <div className='su-topbar-crumb'>{topbarLeft}</div>
            <div className='su-topbar-tools'>{topbarRight}</div>
          </header>
          <main id={id} tabIndex={-1} className='su-main'>
            {children}
          </main>
        </div>
      </div>
    </div>
  )
}
