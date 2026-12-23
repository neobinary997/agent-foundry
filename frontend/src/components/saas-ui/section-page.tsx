import type { ReactNode } from 'react'

export type SectionProps = {
  title: ReactNode
  breadcrumb?: ReactNode
  status?: ReactNode
  actions?: ReactNode
  footer?: ReactNode
}

export function SectionPage({
  title,
  breadcrumb,
  status,
  actions,
  footer,
  children,
  innerScroll,
}: SectionProps & {
  children: ReactNode
  innerScroll?: boolean
}) {
  return (
    <section className='su-section'>
      {breadcrumb && <div>{breadcrumb}</div>}
      <header className='su-heading'>
        <h1>{title}</h1>
        {status}
        {actions && <div className='su-actions'>{actions}</div>}
      </header>
      <div className={innerScroll ? 'su-stack' : 'su-scroll'}>{children}</div>
      {footer && <footer className='su-footer'>{footer}</footer>}
    </section>
  )
}
